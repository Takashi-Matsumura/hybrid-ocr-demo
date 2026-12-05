"""HTTP API for the UI (127.0.0.1:8100). Runs execute one at a time on a background thread
(only one VLM can be loaded, so runs are serialized)."""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from dataclasses import asdict
from pathlib import Path

import psutil
from fastapi import FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from rapidfuzz.distance import Levenshtein

from . import store
from .engines import OCR_ENGINES, VLM_MODELS
from .evalkit import PROFILES, get_profile, match_lines_to_gt
from .evalkit.page import match_lines_by_text
from .pipeline import RunConfig, create_run, execute_run
from .report import evaluate_run
from .vlmctl import loaded_gguf

log = logging.getLogger("ocr_worker")
app = FastAPI(title="hybrid-ocr worker")
# DNS-rebinding guard: a page on another origin can resolve its own hostname to
# 127.0.0.1, but cannot change the Host header it sends. Only loopback names pass.
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "[::1]"],
)
_local = threading.local()
_jobs: queue.Queue[int] = queue.Queue()


def db():
    if not hasattr(_local, "con"):
        _local.con = store.connect()
    return _local.con


def _worker() -> None:
    con = store.connect()
    while True:
        rid = _jobs.get()
        try:
            execute_run(con, rid)
            evaluate_run(con, rid)
        except Exception:  # status/error already recorded on the run row
            log.exception("run %s failed", rid)


@app.on_event("startup")
def _startup() -> None:
    con = db()
    # runs interrupted by a restart are marked failed, queued ones are re-enqueued
    # a run is orphaned only if the process executing it is gone (the CLI may run one concurrently)
    for r in con.execute(
        "SELECT id, env_json FROM runs WHERE status='running'"
    ).fetchall():
        pid = json.loads(r["env_json"] or "{}").get("runner_pid")
        if not pid or not psutil.pid_exists(pid):
            with store.tx(con):
                con.execute(
                    "UPDATE runs SET status='failed', error='runner process exited' WHERE id=?",
                    (r["id"],),
                )
    for r in con.execute("SELECT id FROM runs WHERE status='queued' ORDER BY id"):
        _jobs.put(r["id"])
    threading.Thread(target=_worker, daemon=True).start()


# ------------------------------------------------------------------ meta


@app.get("/health")
def health() -> dict:
    return {"ok": True, "vlm_loaded": loaded_gguf(8090), "queue": _jobs.qsize()}


@app.get("/meta")
def meta() -> dict:
    return {
        "methods": {
            "A": "OCR のみ",
            "B": "VLM のみ（ページ全体）",
            "C": "ハイブリッド（再読 1 モデル）",
            "D": "ハイブリッド（2 モデル合議）",
        },
        "ocr_engines": list(OCR_ENGINES),
        "vlm_models": list(VLM_MODELS),
        "norm_profiles": {k: v.to_dict() for k, v in PROFILES.items()},
        "disputes": ["human", "prefer_vlm", "prefer_ocr", "vote"],
        "defaults": asdict(RunConfig(method="C")),
    }


# ------------------------------------------------------------------ datasets/pages


@app.get("/datasets")
def datasets() -> list[dict]:
    rows = db().execute(
        "SELECT d.*, COUNT(p.id) AS n_pages, SUM(p.gt_json IS NOT NULL) AS n_gt FROM datasets d"
        " LEFT JOIN pages p ON p.dataset_id=d.id GROUP BY d.id ORDER BY d.id"
    )
    return [dict(r) for r in rows]


@app.get("/datasets/{ds_id}/pages")
def dataset_pages(ds_id: int) -> list[dict]:
    rows = db().execute(
        "SELECT id, page_key, width, height, doc_type, kind, level, gt_source, gt_updated_at,"
        " json_array_length(gt_json, '$.lines') AS n_gt_lines,"
        " (SELECT json_array_length(items_json) FROM numeric_gt n WHERE n.page_id=pages.id) AS n_num,"
        " (SELECT COUNT(*) FROM numeric_gt n, json_each(n.items_json) j WHERE n.page_id=pages.id"
        "  AND json_extract(j.value, '$.verified')) AS n_num_verified,"
        " (SELECT json_array_length(items_json) FROM numeric_gt_human h WHERE h.page_id=pages.id) AS n_hnum,"
        " (SELECT done FROM numeric_gt_human h WHERE h.page_id=pages.id) AS hnum_done"
        " FROM pages WHERE dataset_id=? ORDER BY id",
        (ds_id,),
    )
    return [dict(r) for r in rows]


def _page(page_id: int) -> dict:
    r = db().execute("SELECT * FROM pages WHERE id=?", (page_id,)).fetchone()
    if not r:
        raise HTTPException(404, "page not found")
    return dict(r)


@app.get("/pages/{page_id}")
def page(page_id: int) -> dict:
    p = _page(page_id)
    p["gt"] = json.loads(p.pop("gt_json")) if p.get("gt_json") else None
    p.pop("image_path")
    return p


@app.get("/pages/{page_id}/image")
def page_image(page_id: int) -> FileResponse:
    p = _page(page_id)
    path = Path(p["image_path"])
    ds = (
        db()
        .execute("SELECT path FROM datasets WHERE id=?", (p["dataset_id"],))
        .fetchone()
    )
    # only serve files inside the dataset directory registered in the DB
    if not path.resolve().is_relative_to(Path(ds["path"]).resolve()):
        raise HTTPException(403)
    return FileResponse(path)


class GTLine(BaseModel):
    text: str
    bbox: list[float] | None = None
    fields: dict[str, str] = {}


class GTBody(BaseModel):
    lines: list[GTLine]


@app.put("/pages/{page_id}/gt")
def put_gt(page_id: int, body: GTBody) -> dict:
    _page(page_id)
    con = db()
    with store.tx(con):
        con.execute(
            "UPDATE pages SET gt_json=?, gt_source='human', gt_updated_at=? WHERE id=?",
            (
                json.dumps(
                    {"lines": [ln.model_dump() for ln in body.lines]},
                    ensure_ascii=False,
                ),
                time.time(),
                page_id,
            ),
        )
    return {"ok": True}


class NumItem(BaseModel):
    id: str
    type: str
    field: str = ""
    value: str
    source: str
    note: str = ""
    bbox: list[float] | None = None
    verified: bool = False


class NumBody(BaseModel):
    items: list[NumItem]


@app.get("/pages/{page_id}/numbers")
def get_numbers(page_id: int) -> dict:
    _page(page_id)
    r = db().execute("SELECT items_json, updated_at FROM numeric_gt WHERE page_id=?", (page_id,)).fetchone()
    return {"items": json.loads(r["items_json"]) if r else [], "updated_at": r["updated_at"] if r else None}


@app.put("/pages/{page_id}/numbers")
def put_numbers(page_id: int, body: NumBody) -> dict:
    from .evalkit.numbers import SOURCES, TYPES

    _page(page_id)
    for it in body.items:
        if it.type not in TYPES or it.source not in SOURCES:
            raise HTTPException(400, f"bad type/source in item {it.id}")
    con = db()
    with store.tx(con):
        con.execute(
            "INSERT INTO numeric_gt(page_id, items_json, updated_at) VALUES(?,?,?)"
            " ON CONFLICT(page_id) DO UPDATE SET items_json=excluded.items_json, updated_at=excluded.updated_at",
            (page_id, json.dumps([it.model_dump() for it in body.items], ensure_ascii=False), time.time()),
        )
    return {"ok": True}


class HumanNumBody(BaseModel):
    items: list[NumItem]
    done: bool = False


@app.get("/pages/{page_id}/numbers/human")
def get_human_numbers(page_id: int) -> dict:
    _page(page_id)
    r = db().execute("SELECT items_json, done, updated_at FROM numeric_gt_human WHERE page_id=?", (page_id,)).fetchone()
    if not r:
        return {"items": [], "done": False, "updated_at": None}
    return {"items": json.loads(r["items_json"]), "done": bool(r["done"]), "updated_at": r["updated_at"]}


@app.put("/pages/{page_id}/numbers/human")
def put_human_numbers(page_id: int, body: HumanNumBody) -> dict:
    from .evalkit.numbers import SOURCES, TYPES

    _page(page_id)
    for it in body.items:
        if it.type not in TYPES or it.source not in SOURCES:
            raise HTTPException(400, f"bad type/source in item {it.id}")
        if not it.value.strip():
            raise HTTPException(400, f"empty value in item {it.id}")
    con = db()
    with store.tx(con):
        con.execute(
            "INSERT INTO numeric_gt_human(page_id, items_json, done, updated_at) VALUES(?,?,?,?)"
            " ON CONFLICT(page_id) DO UPDATE SET items_json=excluded.items_json, done=excluded.done,"
            " updated_at=excluded.updated_at",
            (page_id, json.dumps([it.model_dump(exclude={"verified"}) for it in body.items], ensure_ascii=False),
             int(body.done), time.time()),
        )
    return {"ok": True}


_draft_engines: dict[str, object] = {}
_draft_lock = threading.Lock()


@app.post("/pages/{page_id}/gt/draft")
def gt_draft(page_id: int, engine: str = "vision") -> dict:
    """OCR the page once to seed a GT draft. Nothing is saved; the UI edits and PUTs it."""
    if engine not in OCR_ENGINES:
        raise HTTPException(400, f"unknown engine: {engine}")
    path = Path(page_image(page_id).path)  # same dataset-directory check as the image route
    from PIL import Image

    with _draft_lock:  # engines are not assumed to be thread-safe
        eng = _draft_engines.get(engine) or _draft_engines.setdefault(
            engine, OCR_ENGINES[engine]()
        )
        with Image.open(path) as im:
            res = eng.read(im.convert("RGB"))
    return {
        "engine": engine,
        "latency_ms": res.latency_ms,
        "lines": [
            {
                "text": ln.text,
                "bbox": [round(v, 1) for v in ln.bbox] if ln.bbox else None,
                "confidence": ln.confidence,
            }
            for ln in res.lines
        ],
    }


# ------------------------------------------------------------------ runs


class RunBody(BaseModel):
    dataset_id: int
    config: dict


@app.post("/runs")
def post_run(body: RunBody) -> dict:
    try:
        cfg = RunConfig(**body.config)
        rid = create_run(db(), body.dataset_id, cfg)
    except (TypeError, AssertionError) as e:
        raise HTTPException(400, f"invalid config: {e}") from e
    _jobs.put(rid)
    return {"id": rid}


@app.get("/runs")
def runs() -> list[dict]:
    rows = db().execute(
        "SELECT r.id, r.dataset_id, d.name AS dataset, r.method, r.config_json, r.status, r.progress, r.error,"
        " r.created_at, r.started_at, r.finished_at, (SELECT COUNT(*) FROM page_results WHERE run_id=r.id) AS n_done"
        " FROM runs r JOIN datasets d ON d.id=r.dataset_id ORDER BY r.id DESC"
    )
    out = []
    for r in rows:
        d = dict(r)
        d["config"] = json.loads(d.pop("config_json"))
        out.append(d)
    return out


def _gt_fingerprint(run_id: int) -> str:
    rows = (
        db()
        .execute(
            "SELECT p.id, p.gt_updated_at, p.gt_json FROM page_results pr JOIN pages p ON p.id=pr.page_id"
            " WHERE pr.run_id=? ORDER BY p.id",
            (run_id,),
        )
        .fetchall()
    )
    return store.sha(
        [
            (r["id"], r["gt_updated_at"])
            for r in rows
            if r["gt_json"] and json.loads(r["gt_json"])["lines"]
        ]
    )


@app.get("/runs/{run_id}/eval")
def run_eval(run_id: int, norm: str = "standard", refresh: bool = False) -> dict:
    con = db()
    run = con.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
    if not run:
        raise HTTPException(404)
    if run["status"] != "done":
        raise HTTPException(409, f"run is {run['status']}")
    ncfg = get_profile(norm)
    if not refresh:
        row = con.execute(
            "SELECT metrics_json FROM evaluations WHERE run_id=? AND norm_json=? AND gt_fingerprint=? ORDER BY id DESC LIMIT 1",
            (run_id, json.dumps(ncfg.to_dict()), _gt_fingerprint(run_id)),
        ).fetchone()
        if row:
            return json.loads(row["metrics_json"])
    return evaluate_run(con, run_id, ncfg)


@app.get("/summary")
def summary(norm: str = "standard") -> list[dict]:
    out = []
    for r in db().execute("SELECT id FROM runs WHERE status='done' ORDER BY id"):
        e = run_eval(r["id"], norm)
        out.append(
            {
                "run_id": r["id"],
                "method": e["method"],
                "config": e["config"],
                "overall": e["overall"],
                "by_kind_level": {
                    k: {"cer": v["cer"], "field_exact": v["field_exact"]}
                    for k, v in e["by_kind_level"].items()
                },
                "sweep": e["sweep"],
                "calibration_line": e["calibration_line"],
                "peak_rss_mb": e["peak_rss_mb"],
            }
        )
    return out


def _ops(a: str, b: str) -> list[list]:
    return [
        [o.tag, o.src_start, o.src_end, o.dest_start, o.dest_end]
        for o in Levenshtein.opcodes(a, b)
    ]


@app.get("/runs/{run_id}/pages/{page_id}")
def run_page(run_id: int, page_id: int) -> dict:
    con = db()
    r = con.execute(
        "SELECT * FROM page_results WHERE run_id=? AND page_id=?", (run_id, page_id)
    ).fetchone()
    if not r:
        raise HTTPException(404)
    p = page(page_id)
    out = json.loads(r["output_json"])
    gt = (p["gt"] or {}).get("lines") or []
    if not gt:
        idx: list[int | None] = [None] * len(out)
    elif out and all(ln.get("bbox") for ln in out):
        idx = match_lines_to_gt(out, gt)
    else:
        idx = match_lines_by_text(out, gt)
    rows = []
    for ln, gi in zip(out, idx, strict=True):
        g = gt[gi]["text"] if gi is not None else None
        o = ln.get("ocr_text", ln["text"] if ln.get("provenance") == "ocr" else None)
        rows.append(
            {
                **ln,
                "gt_index": gi,
                "gt_text": g,
                "ops_gt_final": _ops(g, ln["text"]) if g is not None else None,
                "ops_gt_ocr": _ops(g, o) if g is not None and o is not None else None,
            }
        )
    neighbours = con.execute(
        "SELECT page_id FROM page_results WHERE run_id=? ORDER BY page_id", (run_id,)
    ).fetchall()
    ids = [x["page_id"] for x in neighbours]
    k = ids.index(page_id)
    return {
        "page": p,
        "lines": rows,
        "timing": {
            k2: v
            for k2, v in json.loads(r["timing_json"] or "{}").items()
            if k2 not in ("v1", "v2")
        },
        "mem": json.loads(r["mem_json"] or "{}"),
        "latency_ms": r["latency_ms"],
        "prev": ids[k - 1] if k > 0 else None,
        "next": ids[k + 1] if k + 1 < len(ids) else None,
    }
