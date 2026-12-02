"""Methods A-D.

A: OCR only                      provenance: ocr
B: VLM only (whole page)         provenance: vlm
C: hybrid, one re-read model     provenance: ocr | consensus | vlm | human
D: hybrid, two-model vote        provenance: ocr | consensus | human

Hybrid decision for a line (OCR text o, confidence c):
  c >= tau                     -> keep o                         (ocr)
  c <  tau, re-read v1 by VLM1:
    v1 rejected by guard       -> keep o, flag vlm_rejected      (ocr)
    norm(v1) == norm(o)        -> o                              (consensus)
    otherwise ("dispute"), by config.dispute:
      prefer_vlm  -> v1 (vlm);  prefer_ocr -> o (ocr);  human -> o, needs_human (human)
      vote (D)    -> ask VLM2 for v2:
                       norm(v2) == norm(v1) -> v1 (consensus)
                       norm(v2) == norm(o)  -> o  (consensus)
                       else                 -> o, needs_human (human)

Lines whose confidence is None (engine gives none) are treated as c = -inf when
config.route_none is True (always re-read), otherwise kept.

The VLM re-read is independent of tau (prompt = crop + candidate + neighbour OCR
lines), so with reread_scope="all" every line is re-read once, cached, and any tau
can be replayed exactly without calling the VLM again (see replay_hybrid).
"""

from __future__ import annotations

import json
import os
import time
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image

from . import store
from .engines import VLMEngine, make_ocr
from .engines.vlm import REREAD_MODES, prepare_crop, reread_spec
from .evalkit import normalize, reading_order
from .memwatch import MemWatch
from .vlmctl import ensure_model

PROMPT_VERSION = "reread-v1"


@dataclass
class RunConfig:
    method: str  # A | B | C | D
    ocr_engine: str = "rapid"
    vlm_models: list[str] = field(
        default_factory=lambda: ["qwen3-vl-8b"]
    )  # B: [page model]; C: [m1]; D: [m1, m2]
    tau: float = 0.95
    route_by: str = "line"  # line | min_char
    route_none: bool = True
    dispute: str = "human"  # C: prefer_vlm | prefer_ocr | human ; D: vote
    reread_scope: str = "routed"  # routed | all (all => exact tau replay)
    agree_norm: str = "standard"
    max_len_ratio: float = 1.5
    reread_mode: str = "verify"  # verify (candidate + context) | blind (crop only)
    crop_min_height: int = 0  # upscale line crops shorter than this (px); 0 = off
    vlm_port: int = 8090
    auto_switch: bool = True
    limit: int | None = None  # first N pages (smoke runs)
    page_filter: dict | None = None  # e.g. {"kind": ["clean","blur"], "level": [0,1]}

    def validate(self) -> None:
        assert self.method in "ABCD" and len(self.method) == 1, self.method
        if self.method == "D":
            assert len(self.vlm_models) >= 2, "D needs two VLMs"
            self.dispute = "vote"
        if self.method in "BC":
            assert len(self.vlm_models) >= 1
        assert self.route_by in ("line", "min_char")
        assert self.reread_mode in REREAD_MODES
        assert self.vlm_port not in (8080, 8081)


# ---------------------------------------------------------------- helpers


def _line_conf(ln: dict, route_by: str) -> float | None:
    if route_by == "min_char" and ln.get("chars"):
        cs = [c["confidence"] for c in ln["chars"] if c.get("confidence") is not None]
        if cs:
            return min(cs)
    return ln.get("confidence")


_OCR_ENGINES: dict = {}  # loaded once per process (model load is slow)


def run_ocr(
    con, engine_name: str, page: dict, img: Image.Image
) -> tuple[list[dict], float, bool]:
    eng = _OCR_ENGINES.get(engine_name) or _OCR_ENGINES.setdefault(
        engine_name, make_ocr(engine_name)
    )
    img_sha = store.sha(Path(page["image_path"]).read_bytes())
    key = store.sha("ocr", engine_name, eng.model, img_sha)
    row = con.execute(
        "SELECT result_json FROM ocr_cache WHERE key=?", (key,)
    ).fetchone()
    if row:
        d = json.loads(row["result_json"])
        return d["lines"], d["latencyMs"], True
    r = eng.read(img)
    d = r.to_dict()
    with store.tx(con):
        con.execute(
            "INSERT OR REPLACE INTO ocr_cache(key, result_json, created_at) VALUES(?,?,?)",
            (key, json.dumps(d, ensure_ascii=False), time.time()),
        )
    return d["lines"], d["latencyMs"], False


def vlm_reread(
    con,
    vlm: VLMEngine,
    gguf: str,
    img: Image.Image,
    line: dict,
    before: str | None,
    after: str | None,
    mode: str = "verify",
    min_height: int = 0,
) -> dict:
    # verify + min_height=0 yields the same crop/prompt/schema (and key) as reread-v1
    crop = prepare_crop(img, tuple(line["bbox"]), min_height)
    prompt, schema = reread_spec(mode, line["text"], before, after)
    key = store.sha(
        "reread",
        PROMPT_VERSION,
        vlm.model,
        gguf,
        crop.tobytes(),
        crop.size,
        prompt,
        schema,
    )
    row = con.execute(
        "SELECT result_json FROM vlm_cache WHERE key=?", (key,)
    ).fetchone()
    if row:
        return {**json.loads(row["result_json"]), "cached": True}
    rr = vlm.reread(
        img, tuple(line["bbox"]), line["text"], before, after, mode, min_height
    )
    d = asdict(rr)
    with store.tx(con):
        con.execute(
            "INSERT OR REPLACE INTO vlm_cache(key, model, result_json, created_at) VALUES(?,?,?,?)",
            (key, vlm.model, json.dumps(d, ensure_ascii=False), time.time()),
        )
    return {**d, "cached": False}


def _guard_ok(cand: str, out: str, ratio: float) -> bool:
    lc, lo = len(cand.strip()), len(out.strip())
    if lo == 0:
        return False
    return lo <= max(lc * ratio, lc + 3)


def decide(
    ln: dict,
    conf: float | None,
    tau: float,
    cfg: RunConfig,
    v1: dict | None,
    v2: dict | None,
) -> dict:
    """Pure decision for one line given (possibly cached) VLM answers. Used by run & replay."""
    o = ln["text"]
    norm = cfg.agree_norm
    out = {
        "text": o,
        "bbox": ln.get("bbox"),
        "ocr_text": o,
        "ocr_conf": conf,
        "provenance": "ocr",
        "flags": [],
    }
    routed = (conf is None and cfg.route_none) or (conf is not None and conf < tau)
    out["routed"] = routed
    if not routed:
        return out
    if v1 is None:
        out["flags"].append("vlm_missing")
        return out
    t1 = v1["text"]
    out["vlm1_text"] = t1
    if not _guard_ok(o, t1, cfg.max_len_ratio):
        out["flags"].append("vlm_rejected")
        return out
    if normalize(t1, norm) == normalize(o, norm):
        out["provenance"] = "consensus"
        return out
    out["flags"].append("dispute")
    if cfg.dispute == "prefer_vlm":
        out.update(text=t1, provenance="vlm")
    elif cfg.dispute == "prefer_ocr":
        pass
    elif cfg.dispute == "human":
        out.update(provenance="human", needs_human=True)
    elif cfg.dispute == "vote":
        if v2 is None:
            out["flags"].append("vlm2_missing")
            out.update(provenance="human", needs_human=True)
            return out
        t2 = v2["text"]
        out["vlm2_text"] = t2
        if _guard_ok(o, t2, cfg.max_len_ratio) and normalize(t2, norm) == normalize(
            t1, norm
        ):
            out.update(text=t1, provenance="consensus")
        elif normalize(t2, norm) == normalize(o, norm):
            out.update(provenance="consensus")
        else:
            out.update(provenance="human", needs_human=True)
    return out


def _neighbours(lines: list[dict]) -> list[tuple[str | None, str | None]]:
    return [
        (
            lines[i - 1]["text"] if i > 0 else None,
            lines[i + 1]["text"] if i + 1 < len(lines) else None,
        )
        for i in range(len(lines))
    ]


# ---------------------------------------------------------------- run


def _pages(con, dataset_id: int, cfg: RunConfig) -> list[dict]:
    rows = [
        dict(r)
        for r in con.execute(
            "SELECT * FROM pages WHERE dataset_id=? ORDER BY id", (dataset_id,)
        )
    ]
    f = cfg.page_filter or {}
    for k, allowed in f.items():
        rows = [r for r in rows if r.get(k) in allowed]
    return rows[: cfg.limit] if cfg.limit else rows


def create_run(con, dataset_id: int, cfg: RunConfig) -> int:
    cfg.validate()
    with store.tx(con):
        cur = con.execute(
            "INSERT INTO runs(dataset_id, method, config_json, status, created_at) VALUES(?,?,?,?,?)",
            (dataset_id, cfg.method, json.dumps(asdict(cfg)), "queued", time.time()),
        )
    return int(cur.lastrowid)


def _progress(con, run_id: int, msg: str) -> None:
    with store.tx(con):
        con.execute("UPDATE runs SET progress=? WHERE id=?", (msg, run_id))


def execute_run(con, run_id: int) -> None:
    run = con.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    cfg = RunConfig(**json.loads(run["config_json"]))
    with store.tx(con):
        con.execute(
            "UPDATE runs SET status='running', started_at=?, env_json=? WHERE id=?",
            (time.time(), json.dumps({"runner_pid": os.getpid()}), run_id),
        )
    try:
        with MemWatch(cfg.vlm_port) as mw:
            env = _execute(con, run_id, run["dataset_id"], cfg, mw)
        with store.tx(con):
            con.execute(
                "UPDATE runs SET status='done', finished_at=?, env_json=?, progress=NULL WHERE id=?",
                (time.time(), json.dumps(env), run_id),
            )
    except Exception as e:  # recorded for the UI; re-raised for CLI visibility
        with store.tx(con):
            con.execute(
                "UPDATE runs SET status='failed', finished_at=?, error=? WHERE id=?",
                (time.time(), f"{e}\n{traceback.format_exc()}", run_id),
            )
        raise


def _save(con, run_id, page_id, ocr_lines, output, latency, timing, mem) -> None:
    with store.tx(con):
        con.execute(
            "INSERT OR REPLACE INTO page_results(run_id, page_id, ocr_json, output_json, latency_ms, timing_json, mem_json)"
            " VALUES(?,?,?,?,?,?,?)",
            (
                run_id,
                page_id,
                json.dumps(ocr_lines, ensure_ascii=False)
                if ocr_lines is not None
                else None,
                json.dumps(output, ensure_ascii=False),
                latency,
                json.dumps(timing),
                json.dumps(mem),
            ),
        )


def _execute(con, run_id: int, dataset_id: int, cfg: RunConfig, mw: MemWatch) -> dict:
    pages = _pages(con, dataset_id, cfg)
    env: dict = {"pages": len(pages)}

    if cfg.method == "A":
        for i, p in enumerate(pages):
            _progress(con, run_id, f"OCR {i + 1}/{len(pages)}")
            mw.reset()
            img = Image.open(p["image_path"]).convert("RGB")
            lines, ms, cached = run_ocr(con, cfg.ocr_engine, p, img)
            lines = reading_order(lines)
            out = [
                {**_strip(ln), "provenance": "ocr", "ocr_conf": ln.get("confidence")}
                for ln in lines
            ]
            _save(
                con,
                run_id,
                p["id"],
                lines,
                out,
                ms,
                {"ocr_ms": ms, "ocr_cached": cached},
                mw.snapshot(),
            )
        return env

    if cfg.method == "B":
        model = cfg.vlm_models[0]
        gguf = ensure_model(model, cfg.vlm_port, cfg.auto_switch)
        env["vlm_gguf"] = {model: gguf}
        vlm = VLMEngine(model, cfg.vlm_port)
        for i, p in enumerate(pages):
            _progress(con, run_id, f"VLM page {i + 1}/{len(pages)} ({model})")
            mw.reset()
            img = Image.open(p["image_path"]).convert("RGB")
            r = vlm.read(img)
            out = [
                {"text": ln.text, "bbox": None, "provenance": "vlm"} for ln in r.lines
            ]
            _save(
                con,
                run_id,
                p["id"],
                None,
                out,
                r.latency_ms,
                {
                    "vlm_ms": r.latency_ms,
                    "usage": (r.raw or {}).get("usage"),
                    "raw": (r.raw or {}).get("content"),
                },
                mw.snapshot(),
            )
        return env

    # ---- C / D: staged so only one VLM is loaded at a time
    stage1: dict[int, dict] = {}
    for i, p in enumerate(pages):
        _progress(con, run_id, f"OCR {i + 1}/{len(pages)}")
        mw.reset()
        img = Image.open(p["image_path"]).convert("RGB")
        lines, ms, cached = run_ocr(con, cfg.ocr_engine, p, img)
        lines = reading_order(lines)
        stage1[p["id"]] = {
            "lines": lines,
            "ocr_ms": ms,
            "ocr_cached": cached,
            "mem": mw.snapshot(),
            "v1": {},
            "v2": {},
            "t1": 0.0,
            "t2": 0.0,
        }

    def want_v1(ln: dict) -> bool:
        if not ln.get("bbox"):
            return False
        if cfg.reread_scope == "all":
            return True
        c = _line_conf(ln, cfg.route_by)
        return (c is None and cfg.route_none) or (c is not None and c < cfg.tau)

    m1 = cfg.vlm_models[0]
    gguf1 = ensure_model(m1, cfg.vlm_port, cfg.auto_switch)
    env["vlm_gguf"] = {m1: gguf1}
    vlm1 = VLMEngine(m1, cfg.vlm_port)
    for i, p in enumerate(pages):
        st = stage1[p["id"]]
        _progress(con, run_id, f"re-read {m1} {i + 1}/{len(pages)}")
        img = Image.open(p["image_path"]).convert("RGB")
        nb = _neighbours(st["lines"])
        mw.reset()
        for j, ln in enumerate(st["lines"]):
            if want_v1(ln):
                r = vlm_reread(
                    con,
                    vlm1,
                    gguf1,
                    img,
                    ln,
                    *nb[j],
                    cfg.reread_mode,
                    cfg.crop_min_height,
                )
                st["v1"][j] = r
                if not r["cached"]:
                    st["t1"] += r["latency_ms"]
        st["mem_v1"] = mw.snapshot()

    if cfg.method == "D":
        m2 = cfg.vlm_models[1]
        need = {}
        for p in pages:
            st = stage1[p["id"]]
            for j, ln in enumerate(st["lines"]):
                v1 = st["v1"].get(j)
                if v1 and normalize(v1["text"], cfg.agree_norm) != normalize(
                    ln["text"], cfg.agree_norm
                ):
                    need.setdefault(p["id"], []).append(j)
        env["vote_lines"] = sum(len(v) for v in need.values())
        if need:
            gguf2 = ensure_model(m2, cfg.vlm_port, cfg.auto_switch)
            env["vlm_gguf"][m2] = gguf2
            vlm2 = VLMEngine(m2, cfg.vlm_port)
            for i, (pid, idxs) in enumerate(need.items()):
                st = stage1[pid]
                p = next(x for x in pages if x["id"] == pid)
                _progress(con, run_id, f"vote {m2} {i + 1}/{len(need)}")
                img = Image.open(p["image_path"]).convert("RGB")
                nb = _neighbours(st["lines"])
                mw.reset()
                for j in idxs:
                    r = vlm_reread(
                        con,
                        vlm2,
                        gguf2,
                        img,
                        st["lines"][j],
                        *nb[j],
                        cfg.reread_mode,
                        cfg.crop_min_height,
                    )
                    st["v2"][j] = r
                    if not r["cached"]:
                        st["t2"] += r["latency_ms"]
                st["mem_v2"] = mw.snapshot()

    for p in pages:
        st = stage1[p["id"]]
        out = [
            decide(
                ln,
                _line_conf(ln, cfg.route_by),
                cfg.tau,
                cfg,
                st["v1"].get(j),
                st["v2"].get(j),
            )
            for j, ln in enumerate(st["lines"])
        ]
        mem = {
            k: max((st.get(s) or {}).get(k, 0) for s in ("mem", "mem_v1", "mem_v2"))
            for k in ("worker_rss_mb", "vlm_rss_mb")
        }
        timing = {
            "ocr_ms": st["ocr_ms"],
            "ocr_cached": st["ocr_cached"],
            "vlm1_ms": st["t1"],
            "vlm2_ms": st["t2"],
            "vlm1_calls": len(st["v1"]),
            "vlm2_calls": len(st["v2"]),
        }
        _save(
            con,
            run_id,
            p["id"],
            st["lines"],
            out,
            st["ocr_ms"] + st["t1"] + st["t2"],
            timing,
            mem,
        )
        # keep raw VLM answers for every re-read line so tau can be replayed
        with store.tx(con):
            con.execute(
                "UPDATE page_results SET timing_json=json_set(timing_json, '$.v1', json(?), '$.v2', json(?)) WHERE run_id=? AND page_id=?",
                (
                    json.dumps(
                        {
                            str(k): {
                                "text": v["text"],
                                "mean_logprob": v.get("mean_logprob"),
                            }
                            for k, v in st["v1"].items()
                        },
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {
                            str(k): {
                                "text": v["text"],
                                "mean_logprob": v.get("mean_logprob"),
                            }
                            for k, v in st["v2"].items()
                        },
                        ensure_ascii=False,
                    ),
                    run_id,
                    p["id"],
                ),
            )
    return env


def _strip(ln: dict) -> dict:
    return {"text": ln["text"], "bbox": ln.get("bbox")}


def replay_hybrid(
    cfg: RunConfig, ocr_lines: list[dict], v1: dict, v2: dict, tau: float
) -> list[dict]:
    """Re-decide a stored C/D page at another tau using cached VLM answers.

    Exact only for lines that were re-read (reread_scope="all" re-reads every line).
    Lines routed at the new tau but never re-read are marked vlm_missing.
    """
    return [
        decide(
            ln, _line_conf(ln, cfg.route_by), tau, cfg, v1.get(str(j)), v2.get(str(j))
        )
        for j, ln in enumerate(ocr_lines)
    ]
