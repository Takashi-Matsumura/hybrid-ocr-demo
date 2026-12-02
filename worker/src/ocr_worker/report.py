"""Evaluate stored runs against current GT. Everything here is measured, never estimated."""

from __future__ import annotations

import json
import time
from collections import defaultdict
from statistics import mean, median

from . import store
from .evalkit import (
    ChangeStats,
    NormConfig,
    evaluate_page,
    get_profile,
    match_lines_to_gt,
    normalize,
    page_change,
)
from .pipeline import RunConfig, _line_conf, replay_hybrid

TAU_GRID = [round(0.50 + 0.01 * i, 2) for i in range(51)]  # 0.50 .. 1.00
CONF_BINS = [0.0, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.93, 0.96, 0.98, 0.99, 1.0001]


def _rate(n: int, d: int) -> float | None:
    return n / d if d else None


def _resolve_human(out: list[dict], gt_lines: list[dict]) -> list[dict]:
    """Optimistic bound: lines sent to a human get the GT text of the GT line they cover."""
    idx = match_lines_to_gt(out, gt_lines)
    res = []
    for ln, gi in zip(out, idx, strict=True):
        if ln.get("needs_human") and gi is not None:
            res.append({**ln, "text": gt_lines[gi]["text"]})
        else:
            res.append(ln)
    return res


class Agg:
    def __init__(self) -> None:
        self.n_ref = self.err = self.f_tot = self.f_ok = 0
        self.err_hr = 0
        self.lines = self.routed = self.human = self.vlm_rej = 0
        self.gt_lines = self.gt_missed = 0
        self.has_bbox = False
        self.change = ChangeStats(0, 0, 0, 0, 0, 0)
        self.has_change = False
        self.lat: list[float] = []
        self.pages = 0
        self.fields: dict[str, list[int]] = defaultdict(lambda: [0, 0])

    def to_dict(self) -> dict:
        return {
            "pages": self.pages,
            "chars": self.n_ref,
            "cer": _rate(self.err, self.n_ref),
            "cer_human_resolved": _rate(self.err_hr, self.n_ref),
            "field_exact": _rate(self.f_ok, self.f_tot),
            "fields_total": self.f_tot,
            "field_exact_by_name": {
                k: _rate(v[0], v[1]) for k, v in sorted(self.fields.items())
            },
            "lines": self.lines,
            "routed_rate": _rate(self.routed, self.lines),
            "human_rate": _rate(self.human, self.lines),
            "vlm_rejected": self.vlm_rej,
            # GT lines no output line covers (detection misses); hybrid cannot recover these
            "gt_lines": self.gt_lines,
            "gt_line_miss_rate": _rate(self.gt_missed, self.gt_lines)
            if self.has_bbox
            else None,
            "change_vs_ocr": self.change.to_dict() if self.has_change else None,
            "latency_ms_mean": mean(self.lat) if self.lat else None,
            "latency_ms_median": median(self.lat) if self.lat else None,
        }


def evaluate_run(
    con,
    run_id: int,
    norm: str | NormConfig | dict = "standard",
    with_sweep: bool = True,
) -> dict:
    run = con.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    cfg = RunConfig(**json.loads(run["config_json"]))
    ncfg = get_profile(norm)
    rows = con.execute(
        "SELECT pr.*, p.page_key, p.kind, p.level, p.doc_type, p.gt_json, p.gt_updated_at FROM page_results pr"
        " JOIN pages p ON p.id = pr.page_id WHERE pr.run_id=? ORDER BY p.id",
        (run_id,),
    ).fetchall()

    overall, by_kind, by_kl = Agg(), defaultdict(Agg), defaultdict(Agg)
    per_page = []
    calib = [[0, 0] for _ in CONF_BINS[:-1]]  # [correct, total] per bin (line level)
    calib_char = [[0, 0] for _ in CONF_BINS[:-1]]
    peak_worker = peak_vlm = 0.0
    sweep_inputs = []
    gt_fp = []

    for r in rows:
        if not r["gt_json"]:
            continue
        gt = json.loads(r["gt_json"])["lines"]
        if not gt:
            continue
        gt_fp.append((r["page_id"], r["gt_updated_at"]))
        out = json.loads(r["output_json"])
        ocr = json.loads(r["ocr_json"]) if r["ocr_json"] else None
        timing = json.loads(r["timing_json"] or "{}")
        mem = json.loads(r["mem_json"] or "{}")
        peak_worker = max(peak_worker, mem.get("worker_rss_mb", 0))
        peak_vlm = max(peak_vlm, mem.get("vlm_rss_mb", 0))

        pe, _ = evaluate_page(gt, out, ncfg)
        pe_hr, _ = evaluate_page(gt, _resolve_human(out, gt), ncfg)
        ch = (
            page_change(gt, ocr, out, ncfg)
            if ocr is not None and cfg.method in "CD"
            else None
        )
        n_lines = len(out)
        routed = sum(1 for ln in out if ln.get("routed"))
        human = sum(1 for ln in out if ln.get("needs_human"))
        rej = sum(1 for ln in out if "vlm_rejected" in ln.get("flags", []))
        has_bbox = bool(out) and all(ln.get("bbox") for ln in out)
        covered = (
            {i for i in match_lines_to_gt(out, gt) if i is not None}
            if has_bbox
            else set()
        )
        missed = len(gt) - len(covered) if has_bbox else 0

        for a in (overall, by_kind[r["kind"]], by_kl[f"{r['kind']}{r['level']}"]):
            a.pages += 1
            a.n_ref += pe.n_ref
            a.err += pe.errors
            a.err_hr += pe_hr.errors
            a.f_tot += pe.fields_total
            a.f_ok += pe.fields_correct
            for f in pe.field_results:
                a.fields[f["name"]][0] += int(f["ok"])
                a.fields[f["name"]][1] += 1
            a.lines += n_lines
            a.routed += routed
            a.human += human
            a.vlm_rej += rej
            a.gt_lines += len(gt)
            a.gt_missed += missed
            a.has_bbox = a.has_bbox or has_bbox
            a.lat.append(r["latency_ms"] or 0)
            if ch is not None:
                a.change = a.change + ch
                a.has_change = True

        per_page.append(
            {
                "page_id": r["page_id"],
                "page_key": r["page_key"],
                "kind": r["kind"],
                "level": r["level"],
                "cer": pe.cer,
                "fields_correct": pe.fields_correct,
                "fields_total": pe.fields_total,
                "routed": routed,
                "human": human,
                "gt_missed": missed if has_bbox else None,
                "lines": n_lines,
                "latency_ms": r["latency_ms"],
                "degraded": ch.degraded if ch else None,
                "improved": ch.improved if ch else None,
            }
        )

        # OCR confidence calibration (any method that has OCR lines with bboxes)
        if ocr is not None:
            idx = match_lines_to_gt(ocr, gt)
            for ln, gi in zip(ocr, idx, strict=True):
                c = ln.get("confidence")
                if c is None:
                    continue
                ok = gi is not None and normalize(ln["text"], ncfg) == normalize(
                    gt[gi]["text"], ncfg
                )
                b = _bin(c)
                calib[b][0] += int(ok)
                calib[b][1] += 1
                # char level: only when the line text length matches GT exactly (positional)
                if (
                    ln.get("chars")
                    and gi is not None
                    and len(ln["chars"]) == len(gt[gi]["text"].replace(" ", ""))
                ):
                    gtc = gt[gi]["text"].replace(" ", "")
                    for ch_, g in zip(ln["chars"], gtc, strict=True):
                        if ch_.get("confidence") is None:
                            continue
                        bb = _bin(ch_["confidence"])
                        calib_char[bb][0] += int(
                            normalize(ch_["text"], ncfg) == normalize(g, ncfg)
                        )
                        calib_char[bb][1] += 1
            if cfg.method in "CD" and with_sweep:
                sweep_inputs.append(
                    (gt, ocr, timing.get("v1", {}), timing.get("v2", {}))
                )

    result = {
        "run_id": run_id,
        "method": cfg.method,
        "config": json.loads(run["config_json"]),
        "norm": ncfg.to_dict(),
        "overall": overall.to_dict(),
        "by_kind": {k: v.to_dict() for k, v in sorted(by_kind.items())},
        "by_kind_level": {k: v.to_dict() for k, v in sorted(by_kl.items())},
        "per_page": per_page,
        "calibration_line": _calib_out(calib),
        "calibration_char": _calib_out(calib_char),
        "peak_rss_mb": {"worker": peak_worker, "vlm": peak_vlm},
        "sweep": _sweep(cfg, sweep_inputs, ncfg) if sweep_inputs else None,
    }
    fp = store.sha(gt_fp)
    with store.tx(con):
        con.execute(
            "INSERT INTO evaluations(run_id, norm_json, gt_fingerprint, metrics_json, created_at) VALUES(?,?,?,?,?)",
            (
                run_id,
                json.dumps(ncfg.to_dict()),
                fp,
                json.dumps(result, ensure_ascii=False),
                time.time(),
            ),
        )
    return result


def _bin(c: float) -> int:
    for i in range(len(CONF_BINS) - 1):
        if CONF_BINS[i] <= c < CONF_BINS[i + 1]:
            return i
    return len(CONF_BINS) - 2


def _calib_out(bins: list[list[int]]) -> list[dict]:
    return [
        {
            "lo": CONF_BINS[i],
            "hi": min(1.0, CONF_BINS[i + 1]),
            "n": t,
            "accuracy": _rate(c, t),
        }
        for i, (c, t) in enumerate(bins)
    ]


def _sweep(cfg: RunConfig, inputs: list, ncfg: NormConfig) -> dict:
    """Replay every tau on cached VLM answers. Points where some routed line was never
    re-read are flagged exact=False (only reread_scope="all" gives a fully exact curve)."""
    pts = []
    for tau in TAU_GRID:
        n_ref = err = err_hr = lines = routed = human = missing = 0
        chg = ChangeStats(0, 0, 0, 0, 0, 0)
        for gt, ocr, v1, v2 in inputs:
            out = replay_hybrid(cfg, ocr, v1, v2, tau)
            pe, _ = evaluate_page(gt, out, ncfg)
            pe_hr, _ = evaluate_page(gt, _resolve_human(out, gt), ncfg)
            chg = chg + page_change(gt, ocr, out, ncfg)
            n_ref += pe.n_ref
            err += pe.errors
            err_hr += pe_hr.errors
            lines += len(out)
            routed += sum(1 for ln in out if ln.get("routed"))
            human += sum(1 for ln in out if ln.get("needs_human"))
            missing += sum(1 for ln in out if "vlm_missing" in ln.get("flags", []))
        pts.append(
            {
                "tau": tau,
                "cer": _rate(err, n_ref),
                "cer_human_resolved": _rate(err_hr, n_ref),
                "routed_rate": _rate(routed, lines),
                "human_rate": _rate(human, lines),
                "degradation_rate": chg.degradation_rate,
                "improvement_rate": chg.improvement_rate,
                "exact": missing == 0,
                "missing_rereads": missing,
            }
        )
    exact = [p for p in pts if p["exact"] and p["cer"] is not None]
    best = min(exact, key=lambda p: (p["cer"], p["routed_rate"])) if exact else None
    return {
        "points": pts,
        "best_tau_by_cer": best,
        "route_by": cfg.route_by,
        "line_conf_fn": _line_conf.__name__,
    }
