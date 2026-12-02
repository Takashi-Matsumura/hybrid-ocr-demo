"""CLI: import datasets, run methods, evaluate.

uv run python -m ocr_worker.cli import-synth data/datasets/synth-v1
uv run python -m ocr_worker.cli import-real myscans /path/to/images
uv run python -m ocr_worker.cli run --dataset synth-v1 --method A --ocr rapid [--limit 5]
uv run python -m ocr_worker.cli run --dataset synth-v1 --method C --vlm qwen3-vl-8b --tau 0.95
uv run python -m ocr_worker.cli eval <run_id> [--norm standard]
uv run python -m ocr_worker.cli runs
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import store
from .pipeline import RunConfig, create_run, execute_run
from .report import evaluate_run


def _ds_id(con, name: str) -> int:
    row = con.execute("SELECT id FROM datasets WHERE name=?", (name,)).fetchone()
    if not row:
        raise SystemExit(f"unknown dataset {name}")
    return row[0]


def fmt(v) -> str:
    return "-" if v is None else (f"{v:.4f}" if isinstance(v, float) else str(v))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("import-synth")
    s.add_argument("dir", type=Path)
    s = sub.add_parser("import-real")
    s.add_argument("name")
    s.add_argument("dir", type=Path)
    s = sub.add_parser("run")
    s.add_argument("--dataset", required=True)
    s.add_argument("--method", required=True, choices=list("ABCD"))
    s.add_argument("--ocr", default="rapid")
    s.add_argument("--vlm", default="qwen3-vl-8b", help="comma separated; D needs two")
    s.add_argument("--tau", type=float, default=0.95)
    s.add_argument("--route-by", default="line", choices=["line", "min_char"])
    s.add_argument(
        "--dispute",
        default="human",
        choices=["human", "prefer_vlm", "prefer_ocr", "vote"],
    )
    s.add_argument("--scope", default="routed", choices=["routed", "all"])
    s.add_argument("--reread-mode", default="verify", choices=["verify", "blind"])
    s.add_argument("--crop-min-height", type=int, default=0)
    s.add_argument("--limit", type=int)
    s.add_argument("--filter", help='JSON, e.g. {"kind":["clean"]}')
    s = sub.add_parser("eval")
    s.add_argument("run_id", type=int)
    s.add_argument("--norm", default="standard")
    s.add_argument("--json", action="store_true")
    sub.add_parser("runs")
    a = ap.parse_args()
    con = store.connect()

    if a.cmd == "import-synth":
        print("dataset id", store.import_synth(con, a.dir))
    elif a.cmd == "import-real":
        print("dataset id", store.import_real(con, a.name, a.dir))
    elif a.cmd == "run":
        cfg = RunConfig(
            method=a.method,
            ocr_engine=a.ocr,
            vlm_models=a.vlm.split(","),
            tau=a.tau,
            route_by=a.route_by,
            dispute=a.dispute,
            reread_scope=a.scope,
            reread_mode=a.reread_mode,
            crop_min_height=a.crop_min_height,
            limit=a.limit,
            page_filter=json.loads(a.filter) if a.filter else None,
        )
        rid = create_run(con, _ds_id(con, a.dataset), cfg)
        print("run", rid)
        execute_run(con, rid)
        print("done; evaluating")
        _print_eval(evaluate_run(con, rid))
    elif a.cmd == "eval":
        res = evaluate_run(con, a.run_id, a.norm)
        if a.json:
            print(json.dumps(res, ensure_ascii=False, indent=1))
        else:
            _print_eval(res)
    elif a.cmd == "runs":
        for r in con.execute(
            "SELECT id, method, status, config_json, created_at FROM runs ORDER BY id"
        ):
            c = json.loads(r["config_json"])
            print(
                r["id"],
                r["method"],
                r["status"],
                c["ocr_engine"],
                c["vlm_models"],
                c["tau"],
            )


def _print_eval(res: dict) -> None:
    o = res["overall"]
    print(
        f"run {res['run_id']} method {res['method']}  pages={o['pages']} chars={o['chars']}"
    )
    keys = [
        "cer",
        "cer_human_resolved",
        "field_exact",
        "routed_rate",
        "human_rate",
        "gt_line_miss_rate",
        "latency_ms_mean",
    ]
    print("  overall: " + "  ".join(f"{k}={fmt(o[k])}" for k in keys))
    if o["change_vs_ocr"]:
        c = o["change_vs_ocr"]
        print(
            f"  vs OCR: degradation={fmt(c['degradation_rate'])} ({c['degraded']}/{c['base_correct']})"
            f"  improvement={fmt(c['improvement_rate'])} ({c['improved']}/{c['base_wrong']})"
            f"  hallucinated_ins={c['hallucinated_ins']}"
        )
    print("  by kind+level (cer / field_exact):")
    for k, v in res["by_kind_level"].items():
        print(f"    {k:10s} {fmt(v['cer'])}  {fmt(v['field_exact'])}")
    print("  peak RSS MB:", res["peak_rss_mb"])


if __name__ == "__main__":
    main()
