"""Score every finished run on a dataset against its numeric GT (numeric_gt table).

  uv run python scripts/score_numbers.py --dataset tax-slips-v1 [--gt human|claude] [--verified-only] [--json out.json] [--misses RUN_ID]

--gt human (default) uses the person-entered numeric_gt_human, pages marked done only;
--gt claude uses Claude's draft in numeric_gt.

Reports, per run: share of numeric items whose digits appear in the page output (loose: in the
reading-order digit stream; strict: inside one output line) and the digit error rate (edit
distance to the closest substring / GT digits), overall and by how the number was written
(printed / handwritten / stamp) and by type. Items with fewer than 3 key characters are not
scored (see evalkit.numbers).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from ocr_worker.evalkit.numbers import SOURCES, TYPES, score_page, summarize

DB = Path(__file__).resolve().parents[1] / "data" / "experiments.db"


def label(cfg: dict) -> str:
    m = cfg["method"]
    if m == "A":
        return f"A {cfg['ocr_engine']}"
    if m == "B":
        return f"B {cfg['vlm_models'][0]}"
    return f"{m} {cfg['ocr_engine']}+{cfg['vlm_models'][0]}"


def pct(x) -> str:
    return "  —  " if x is None else f"{100 * x:5.1f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--gt", choices=("human", "claude"), default="human")
    ap.add_argument("--verified-only", action="store_true", help="claude GT: verified items only")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--misses", type=int, help="print the missed items of this run")
    a = ap.parse_args()
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    ds = con.execute("SELECT id FROM datasets WHERE name=?", (a.dataset,)).fetchone()["id"]
    gt = {}
    q = (
        "SELECT p.id, p.page_key, n.items_json FROM numeric_gt_human n JOIN pages p ON p.id=n.page_id"
        " WHERE p.dataset_id=? AND n.done=1"
        if a.gt == "human"
        else "SELECT p.id, p.page_key, n.items_json FROM numeric_gt n JOIN pages p ON p.id=n.page_id WHERE p.dataset_id=?"
    )
    for r in con.execute(q, (ds,)):
        items = json.loads(r["items_json"])
        if a.verified_only:
            items = [x for x in items if x.get("verified")]
        gt[r["id"]] = (r["page_key"], items)
    n_items = sum(len(v[1]) for v in gt.values())
    n_ver = sum(1 for v in gt.values() for x in v[1] if x.get("verified"))
    if not gt:
        raise SystemExit(f"no {a.gt} numeric GT yet")
    print(f"numeric GT ({a.gt}): {len(gt)} pages, {n_items} items ({n_ver} verified)\n")

    runs = con.execute("SELECT id, config_json FROM runs WHERE dataset_id=? AND status='done' ORDER BY id", (ds,)).fetchall()
    report = []
    hdr = f"{'run':>4} {'method':<22} {'loose%':>6} {'line%':>6} {'digErr%':>7} | " + " ".join(f"{s[:5]:>6}" for s in SOURCES) + " | " + " ".join(f"{t[:6]:>6}" for t in TYPES)
    print(hdr)
    for r in runs:
        cfg = json.loads(r["config_json"])
        outs = {x["page_id"]: json.loads(x["output_json"]) for x in con.execute("SELECT page_id, output_json FROM page_results WHERE run_id=?", (r["id"],))}
        allsc, misses = [], []
        for pid, (pk, items) in gt.items():
            if pid not in outs:
                continue
            sc = score_page(items, outs[pid])
            allsc += sc
            for it, x in zip(items, sc, strict=True):
                if x.scored and not x.found:
                    misses.append((pk, it["field"], it["value"], it["source"], x.digit_errors))
        tot = summarize(allsc)
        by_src = {s: summarize([x for x in allsc if x.source == s]) for s in SOURCES}
        by_type = {t: summarize([x for x in allsc if x.type == t]) for t in TYPES}
        lab = label(cfg)
        print(f"{r['id']:>4} {lab:<22} {pct(tot['exact_rate']):>6} {pct(tot['line_rate']):>6} {pct(tot['digit_error_rate']):>7} | "
              + " ".join(f"{pct(by_src[s]['exact_rate']):>6}" for s in SOURCES) + " | "
              + " ".join(f"{pct(by_type[t]['exact_rate']):>6}" for t in TYPES))
        report.append({"run_id": r["id"], "label": lab, "total": tot, "by_source": by_src, "by_type": by_type, "n_pages": len(outs)})
        if a.misses == r["id"]:
            miss_out = misses
    first = report[0]["total"] if report else None
    if first:
        print(f"\nscored items per run: {first['items']} (+{first['unscored_short']} shorter than 3 chars, not scored)")
        print("items by source:", {s: report[0]['by_source'][s]['items'] for s in SOURCES})
        print("items by type:  ", {t: report[0]['by_type'][t]['items'] for t in TYPES})
    if a.misses is not None:
        print(f"\nmisses of run {a.misses}:")
        for m in miss_out:
            print("  ", m)
    if a.json:
        a.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
