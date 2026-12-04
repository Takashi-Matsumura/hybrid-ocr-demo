"""GT-free comparison of runs on a dataset without ground truth.

  uv run python scripts/real_agree.py --dataset tax-slips-v1 [--json out.json]

- agreement: order-free character F1 between two runs' page texts (bag of characters after
  the 'standard' normalization, whitespace dropped), averaged over pages. Order-free because
  page-level VLMs (B) choose their own reading order.
- runaway: pages whose output is more than RUNAWAY x the median length over all runs of that page.
- latency: mean / median ms per page; lines per page.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics as st
from collections import Counter
from pathlib import Path

from ocr_worker.evalkit.normalize import normalize

DB = Path(__file__).resolve().parents[1] / "data" / "experiments.db"
RUNAWAY = 2.0


def label(cfg: dict) -> str:
    m = cfg["method"]
    if m == "A":
        return f"A {cfg['ocr_engine']}"
    if m == "B":
        return f"B {cfg['vlm_models'][0]}"
    return f"{m} {cfg['ocr_engine']}+{','.join(cfg['vlm_models'][:2])}"


def chars(lines: list[dict]) -> Counter:
    return Counter(c for ln in lines for c in normalize(ln["text"], "standard") if not c.isspace())


def f1(a: Counter, b: Counter) -> float | None:
    na, nb = sum(a.values()), sum(b.values())
    if na == 0 and nb == 0:
        return None
    inter = sum((a & b).values())
    return 2 * inter / (na + nb)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    ds = con.execute("SELECT id FROM datasets WHERE name=?", (a.dataset,)).fetchone()["id"]
    runs = []
    for r in con.execute("SELECT id, config_json FROM runs WHERE dataset_id=? AND status='done' ORDER BY id", (ds,)):
        cfg = json.loads(r["config_json"])
        pages = {
            x["page_key"]: (json.loads(x["output_json"]), x["latency_ms"])
            for x in con.execute(
                "SELECT p.page_key, pr.output_json, pr.latency_ms FROM page_results pr"
                " JOIN pages p ON p.id=pr.page_id WHERE pr.run_id=?",
                (r["id"],),
            )
        }
        runs.append({"id": r["id"], "label": label(cfg), "pages": pages})
    # keep the latest run per label
    by_label = {}
    for r in runs:
        by_label[r["label"]] = r
    runs = list(by_label.values())
    keys = sorted(set.intersection(*(set(r["pages"]) for r in runs)))
    bags = {r["label"]: {k: chars(r["pages"][k][0]) for k in keys} for r in runs}

    print(f"pages compared: {len(keys)}\n")
    print(f"{'run':>4} {'method':<30} {'lines/pg':>8} {'chars/pg':>8} {'mean':>8} {'median':>8} runaway pages")
    stats = []
    for r in runs:
        lens = {k: sum(bags[r["label"]][k].values()) for k in keys}
        run_away = []
        for k in keys:
            med = st.median(sum(bags[x["label"]][k].values()) for x in runs)
            if med and lens[k] > RUNAWAY * med:
                run_away.append(f"{k}({lens[k]}/{med:.0f})")
        lat = [r["pages"][k][1] for k in keys if r["pages"][k][1] is not None]
        nl = st.mean(len(r["pages"][k][0]) for k in keys)
        s = {"run_id": r["id"], "label": r["label"], "lines_per_page": nl,
             "chars_per_page": st.mean(lens.values()), "latency_mean_ms": st.mean(lat) if lat else None,
             "latency_median_ms": st.median(lat) if lat else None, "runaway": run_away}
        stats.append(s)
        print(f"{r['id']:>4} {r['label']:<30} {nl:>8.1f} {s['chars_per_page']:>8.0f}"
              f" {s['latency_mean_ms'] / 1000:>7.1f}s {s['latency_median_ms'] / 1000:>7.1f}s {' '.join(run_away) or '-'}")

    labels = [r["label"] for r in runs]
    mat = {}
    for x in labels:
        for y in labels:
            vals = [v for k in keys if (v := f1(bags[x][k], bags[y][k])) is not None]
            mat[(x, y)] = st.mean(vals) if vals else None
    print("\norder-free char F1 between runs (mean over pages)")
    short = [lb.replace("qwen3-vl-8b", "qwen").replace("gemma-4-12b", "gemma").replace("glm-ocr", "glm") for lb in labels]
    print(" " * 22 + "".join(f"{s[:10]:>11}" for s in short))
    for x, sx in zip(labels, short):
        print(f"{sx:<22}" + "".join(f"{mat[(x, y)]:>11.3f}" for y in labels))
    # each run vs the consensus of the others (mean F1 to all other runs)
    print("\nmean F1 to all other runs")
    for x, sx in sorted(zip(labels, short), key=lambda t: -st.mean(mat[(t[0], y)] for y in labels if y != t[0])):
        print(f"  {sx:<22} {st.mean(mat[(x, y)] for y in labels if y != x):.3f}")
    if a.json:
        a.json.write_text(json.dumps({"stats": stats, "f1": {f"{x} | {y}": v for (x, y), v in mat.items()}},
                                     ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
