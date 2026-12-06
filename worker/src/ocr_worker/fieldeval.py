"""Field-level comparison of OCR engines, VLMs and hybrids on the template fields of real scans.

The GT is the person-made one: every field of a dataset's templates whose judged value went into
the page's person-entered numeric GT (ids tpl<template id>-<field id>, pages marked done).
Each engine reads every field from the same crop; reads are cached as JSON lines under
data/field_eval/<dataset>/<engine>.jsonl so a run can stop and resume. Scoring and the summary
are computed from those files only (scripts/eval_fields.py drives both).
"""

from __future__ import annotations

import json
import math
import sqlite3
import time
from collections import Counter, defaultdict
from pathlib import Path

from .evalkit.fields import OCR_KINDS, hybrid_pick, score_field
from .store import DATA

OUT = DATA / "field_eval"
OCR_NAMES = ("paddle", "rapid", "vision")
VLM_NAMES = ("qwen3-vl-8b", "gemma-4-12b", "glm-ocr")
TAUS = (0.8, 0.9, 0.95, 0.99)


# ------------------------------------------------------------------ fields and GT


def load_fields(con: sqlite3.Connection, dataset: str) -> list[dict]:
    """Every template field of the dataset with its GT value, in page then field order."""
    rows = con.execute(
        "SELECT t.id AS tid, t.fields_json, p.id AS page_id, p.page_key, p.image_path, h.items_json"
        " FROM form_templates t JOIN pages p ON p.id=t.ref_page_id JOIN datasets d ON d.id=p.dataset_id"
        " JOIN numeric_gt_human h ON h.page_id=p.id AND h.done=1"
        " WHERE d.name=? ORDER BY p.page_key, t.id",
        (dataset,),
    ).fetchall()
    out = []
    for r in rows:
        gt = {it["id"]: it for it in json.loads(r["items_json"])}
        for f in json.loads(r["fields_json"]):
            it = gt.get(f"tpl{r['tid']}-{f['id']}")
            if not it:
                continue  # not judged, or judged × without a value: no GT
            last = f.get("last") or {}
            out.append(
                {
                    "key": f"{r['tid']}:{f['id']}",
                    "page_id": r["page_id"],
                    "page_key": r["page_key"],
                    "image_path": r["image_path"],
                    "name": f["name"],
                    "type": f["type"],
                    "source": f["source"],
                    "bbox": f["bbox"],
                    "options": f.get("options"),
                    "era_default": f.get("era_default"),
                    "gt": it["value"],
                    # how the GT came about: "ok" = the person confirmed the trial read of gt_model,
                    # "fix" = the person typed it in after judging that read wrong
                    "gt_origin": "ok" if last.get("ok") is True else "fix",
                    "gt_model": last.get("model"),
                }
            )
    return out


# ------------------------------------------------------------------ cache files


def out_dir(dataset: str) -> Path:
    return OUT / dataset


def load_reads(dataset: str, engine: str) -> dict[str, dict]:
    p = out_dir(dataset) / f"{engine}.jsonl"
    if not p.exists():
        return {}
    reads = {}
    for line in p.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            reads[r["key"]] = r
    return reads


def append_read(dataset: str, engine: str, rec: dict) -> None:
    d = out_dir(dataset)
    d.mkdir(parents=True, exist_ok=True)
    with (d / f"{engine}.jsonl").open("a") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def write_meta(dataset: str, engine: str, meta: dict) -> None:
    d = out_dir(dataset)
    d.mkdir(parents=True, exist_ok=True)
    meta = {**meta, "written_at": time.time()}
    (d / f"{engine}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))


def load_meta(dataset: str, engine: str) -> dict:
    p = out_dir(dataset) / f"{engine}.meta.json"
    return json.loads(p.read_text()) if p.exists() else {}


# ------------------------------------------------------------------ scoring


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval of a proportion k/n."""
    if n == 0:
        return None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, c - h), min(1.0, c + h)


def applicable(engine: str, field: dict) -> bool:
    return engine not in OCR_NAMES or field["type"] in OCR_KINDS


def scored(field: dict, pred: str) -> dict:
    s = score_field(field["gt"], pred, field["type"], field["source"], field.get("era_default"))
    return {"exact": s.exact, "cer": s.cer, "gt_key": s.gt_key, "pred_key": s.pred_key}


def _rate(k: int, n: int) -> dict:
    ci = wilson(k, n)
    return {"n": n, "ok": k, "rate": k / n if n else None, "ci": ci}


def engine_summary(fields: list[dict], reads: dict[str, dict], engine: str) -> dict:
    """Exact-match rate overall, by how the field was written and by kind; latency of the reads."""
    rows = [(f, reads[f["key"]]) for f in fields if applicable(engine, f) and f["key"] in reads]
    ok = [scored(f, r["pred"])["exact"] for f, r in rows]
    by_src: dict[str, list[bool]] = defaultdict(list)
    by_kind: dict[str, list[bool]] = defaultdict(list)
    for (f, _), e in zip(rows, ok, strict=True):
        by_src[f["source"]].append(e)
        by_kind[f["type"]].append(e)
    lat = sorted(r["latency_ms"] for _, r in rows if r.get("latency_ms") is not None)
    cers = [c for f, r in rows if (c := scored(f, r["pred"])["cer"]) is not None]
    return {
        "engine": engine,
        "applicable": sum(1 for f in fields if applicable(engine, f)),
        "read": len(rows),
        "overall": _rate(sum(ok), len(ok)),
        "by_source": {k: _rate(sum(v), len(v)) for k, v in by_src.items()},
        "by_kind": {k: _rate(sum(v), len(v)) for k, v in by_kind.items()},
        "cer_mean": sum(cers) / len(cers) if cers else None,
        "latency_ms_median": lat[len(lat) // 2] if lat else None,
        "latency_ms_mean": sum(lat) / len(lat) if lat else None,
    }


def hybrid_summary(fields: list[dict], ocr: dict[str, dict], vlm: dict[str, dict], tau: float) -> dict:
    """OCR keeps printed fields it is sure of; handwriting, stamps, choices and unsure reads go to the VLM."""
    ok = vlm_calls = n = 0
    for f in fields:
        o, v = ocr.get(f["key"]), vlm.get(f["key"])
        if v is None or (applicable("rapid", f) and o is None):
            continue
        to_vlm = not applicable("rapid", f) or hybrid_pick(f["source"], o.get("conf"), o["pred"], tau)
        pred = v["pred"] if to_vlm else o["pred"]
        n += 1
        vlm_calls += to_vlm
        ok += scored(f, pred)["exact"]
    return {"tau": tau, **_rate(ok, n), "vlm_share": vlm_calls / n if n else None}


def review_summary(fields: list[dict], final: dict[str, dict], check: dict[str, dict]) -> dict:
    """Use `final`'s reads, and send a field to a person when `check` reads it differently.

    Reports how many fields go to a person, how many of `final`'s errors that catches, and the error
    rate left if the person fixes every field sent to them (a simulation: it assumes the person is right).
    """
    n = sent = errors = caught = 0
    for f in fields:
        a, b = final.get(f["key"]), check.get(f["key"])
        if a is None:
            continue
        n += 1
        sa = scored(f, a["pred"])
        differs = b is not None and scored(f, b["pred"])["pred_key"] != sa["pred_key"]
        sent += differs
        if not sa["exact"]:
            errors += 1
            caught += differs
    return {
        "n": n,
        "sent": sent,
        "sent_share": sent / n if n else None,
        "errors": errors,
        "caught": caught,
        "error_rate_before": errors / n if n else None,
        "error_rate_after_review": (errors - caught) / n if n else None,
    }


def audit_list(fields: list[dict], reads: dict[str, dict[str, dict]], min_agree: int = 2) -> list[dict]:
    """Fields whose GT is a confirmed trial read, but where `min_agree` or more other engines agree on
    one different value: the places where a slip in confirming the trial read would hide.
    """
    out = []
    for f in fields:
        if f["gt_origin"] != "ok":
            continue
        others = Counter()
        preds: dict[str, str] = {}
        for eng, rs in reads.items():
            r = rs.get(f["key"])
            if r is None or eng == f["gt_model"] or not applicable(eng, f):
                continue
            s = scored(f, r["pred"])
            preds[eng] = r["pred"]
            if not s["exact"] and s["pred_key"]:
                others[s["pred_key"]] += 1
        if others and others.most_common(1)[0][1] >= min_agree:
            key, k = others.most_common(1)[0]
            out.append({**{x: f[x] for x in ("key", "page_key", "name", "type", "source", "gt")},
                        "alt_key": key, "agree": k, "preds": preds})
    return out


__all__ = [
    "OCR_NAMES", "OUT", "TAUS", "VLM_NAMES", "append_read", "applicable", "audit_list", "engine_summary",
    "hybrid_summary", "load_fields", "load_meta", "load_reads", "review_summary", "scored", "wilson", "write_meta",
]
