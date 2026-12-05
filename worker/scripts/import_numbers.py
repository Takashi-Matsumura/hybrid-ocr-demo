"""Import a numeric GT draft (TSV) into numeric_gt, unverified.

  uv run python scripts/import_numbers.py --dataset tax-slips-v1 draft.tsv [--replace]

TSV columns: page, type, field, value, source, note. Each item gets a bbox guessed from the
latest A runs on the dataset (the OCR line whose number key equals, or else contains, the
item's key), so the review screen can show the spot. Pages that already have numeric GT
are skipped unless --replace.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

from ocr_worker import store
from ocr_worker.evalkit.numbers import SOURCES, TYPES, num_key


def guess_bbox(key: str, kind: str, lines: list[dict]) -> list[float] | None:
    if len(key) < 2:
        return None
    best = None
    for ln in lines:
        if not ln.get("bbox"):
            continue
        k = num_key(ln["text"], kind)
        if k == key:
            return ln["bbox"]
        if key in k and (best is None or len(k) < best[0]):
            best = (len(k), ln["bbox"])
    return best[1] if best else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("tsv", type=Path)
    ap.add_argument("--replace", action="store_true")
    a = ap.parse_args()
    con = store.connect()
    ds = con.execute("SELECT id FROM datasets WHERE name=?", (a.dataset,)).fetchone()["id"]
    pages = {r["page_key"]: r["id"] for r in con.execute("SELECT id, page_key FROM pages WHERE dataset_id=?", (ds,))}
    # OCR lines of the latest A run per engine
    a_lines: dict[str, list[dict]] = {}
    for r in con.execute(
        "SELECT pr.page_id, pr.output_json FROM page_results pr WHERE pr.run_id IN ("
        " SELECT MAX(id) FROM runs WHERE dataset_id=? AND method='A' AND status='done'"
        " GROUP BY json_extract(config_json, '$.ocr_engine'))",
        (ds,),
    ):
        a_lines.setdefault(r["page_id"], []).extend(json.loads(r["output_json"]))
    rows = list(csv.DictReader(a.tsv.open(encoding="utf-8"), delimiter="\t"))
    by_page: dict[str, list[dict]] = {}
    for i, r in enumerate(rows):
        if r["page"] not in pages:
            raise SystemExit(f"unknown page {r['page']}")
        if r["type"] not in TYPES or r["source"] not in SOURCES:
            raise SystemExit(f"bad type/source on row {i + 2}")
        pid = pages[r["page"]]
        key = num_key(r["value"], r["type"])
        by_page.setdefault(r["page"], []).append({
            "id": f"n{len(by_page.get(r['page'], [])) + 1}", "type": r["type"], "field": r["field"],
            "value": r["value"], "source": r["source"], "note": (r.get("note") or "").strip(),
            "bbox": guess_bbox(key, r["type"], a_lines.get(pid, [])), "verified": False,
        })
    n_new = n_box = 0
    with store.tx(con):
        for pk, items in by_page.items():
            pid = pages[pk]
            exists = con.execute("SELECT 1 FROM numeric_gt WHERE page_id=?", (pid,)).fetchone()
            if exists and not a.replace:
                print(f"skip {pk}: numeric GT exists (use --replace)")
                continue
            con.execute(
                "INSERT INTO numeric_gt(page_id, items_json, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(page_id) DO UPDATE SET items_json=excluded.items_json, updated_at=excluded.updated_at",
                (pid, json.dumps(items, ensure_ascii=False), time.time()),
            )
            n_new += len(items)
            n_box += sum(1 for it in items if it["bbox"])
    print(f"imported {n_new} items on {len(by_page)} pages; bbox guessed for {n_box}")


if __name__ == "__main__":
    main()
