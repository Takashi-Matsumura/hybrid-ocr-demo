"""Read every template field of a dataset with each engine, then compare against the person-made GT.

  uv run python scripts/eval_fields.py fields --dataset tax-slips-v1
  uv run python scripts/eval_fields.py run    --dataset tax-slips-v1 --engines rapid,paddle,vision
  uv run python scripts/eval_fields.py run    --dataset tax-slips-v1 --engines qwen3-vl-8b,gemma-4-12b,glm-ocr
  uv run python scripts/eval_fields.py report --dataset tax-slips-v1 [--json out.json] [--audit audit.json]

run: every engine reads the same crop of each field (the crop the template screen sends to the VLM:
padded, wider for stamps, upscaled to 64 px high). VLMs get the field's name, kind and source as set
by the person (no auto mode) and the same prompts for every model; the llama-server on :8090 is
switched model by model. Reads are appended to data/field_eval/<dataset>/<engine>.jsonl; fields
already read are skipped, so a stopped run resumes. --redo reads them again.

While a VLM engine runs, trial reads on the template screen would switch the model under it: do not
use them until the run is done.
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from PIL import Image

from ocr_worker import store
from ocr_worker.engines import OCR_ENGINES
from ocr_worker.engines.vlm import (
    STAMP_PAD,
    VLMEngine,
    expand_bbox,
    prepare_crop,
    read_field,
    stamp_bbox,
)
from ocr_worker.evalkit.page import reading_order
from ocr_worker.fieldeval import (
    OCR_NAMES,
    TAUS,
    VLM_NAMES,
    append_read,
    applicable,
    audit_list,
    engine_summary,
    hybrid_summary,
    load_fields,
    load_meta,
    load_reads,
    out_dir,
    review_summary,
    write_meta,
)
from ocr_worker.memwatch import MemWatch

MIN_HEIGHT = 64  # same upscaling as the template screen's reads


def _images():
    cache: dict[str, Image.Image] = {}

    def get(path: str) -> Image.Image:
        if path not in cache:
            cache.clear()  # fields come page by page: keep one page in memory
            cache[path] = Image.open(path).convert("RGB")
        return cache[path]

    return get


def read_ocr(eng, img: Image.Image, f: dict) -> dict:
    """OCR the same crop the VLM gets, then keep the lines whose centre lies in the person's box.

    The crop's margin takes in labels and neighbouring rows; the VLM is told to leave them out, so OCR
    lines outside the box are dropped to compare like with like. A stamp's box is widened by half the
    stamp margin first, as stamps stick out of the box they were drawn around.
    """
    stamp = f["source"] == "stamp"
    bbox = tuple(f["bbox"])
    crop = prepare_crop(img, bbox, MIN_HEIGHT, stamp=stamp)
    box = stamp_bbox(bbox, img.width, img.height) if stamp else expand_bbox(bbox, img.width, img.height)
    x0, y0, _x1, y1 = (round(v) for v in box)
    k = crop.height / (y1 - y0)  # prepare_crop's upscaling (1 when not upscaled)
    keep = stamp_bbox(bbox, img.width, img.height, STAMP_PAD / 2) if stamp else bbox
    res = eng.read(crop)
    lines = reading_order([{"text": ln.text, "bbox": ln.bbox, "confidence": ln.confidence} for ln in res.lines])

    def inside(ln: dict) -> bool:
        if ln["bbox"] is None:
            return True
        cx = x0 + (ln["bbox"][0] + ln["bbox"][2]) / 2 / k
        cy = y0 + (ln["bbox"][1] + ln["bbox"][3]) / 2 / k
        return keep[0] <= cx <= keep[2] and keep[1] <= cy <= keep[3]

    kept = [ln for ln in lines if inside(ln)]
    confs = [ln["confidence"] for ln in kept if ln["confidence"] is not None]
    return {
        "pred": " ".join(ln["text"] for ln in kept).strip(),
        "conf": min(confs) if confs else None,
        "lines": [[ln["text"], ln["confidence"], inside(ln)] for ln in lines],  # every line, and whether kept
        "latency_ms": res.latency_ms,
    }


def read_vlm(eng: VLMEngine, img: Image.Image, f: dict) -> dict:
    r = read_field(eng, img, tuple(f["bbox"]), f["name"], f["type"], f["source"], auto=False, options=f.get("options"))
    return {"pred": r.value, "conf": None, "struck": r.struck, "raw": r.raw, "latency_ms": r.latency_ms}


def cmd_run(con, dataset: str, engines: list[str], redo: bool) -> None:
    fields = load_fields(con, dataset)
    if con.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():
        sys.exit("an experiment run is using the VLM; wait for it to finish")
    get_img = _images()
    for name in engines:
        if name not in OCR_NAMES and name not in VLM_NAMES:
            sys.exit(f"unknown engine {name}")
        done = {} if redo else load_reads(dataset, name)
        if redo:
            (out_dir(dataset) / f"{name}.jsonl").unlink(missing_ok=True)
        todo = [f for f in fields if applicable(name, f) and f["key"] not in done]
        print(f"{name}: {len(todo)} to read ({len(done)} cached)", flush=True)
        if not todo:
            continue
        if name in VLM_NAMES:
            from ocr_worker.vlmctl import ensure_model

            model_file = ensure_model(name)
            eng = VLMEngine(name)
            version = model_file
        else:
            eng = OCR_ENGINES[name]()
            version = getattr(eng, "model", name)
        t0 = time.time()
        with MemWatch() as mem:
            for i, f in enumerate(todo, 1):
                img = get_img(f["image_path"])
                try:
                    rec = read_vlm(eng, img, f) if name in VLM_NAMES else read_ocr(eng, img, f)
                except Exception as e:  # noqa: BLE001 -- one failed field must not stop a long run; it shows up as unread
                    print(f"  {f['page_key']} {f['name']}: {type(e).__name__}: {e}", flush=True)
                    continue
                append_read(dataset, name, {"key": f["key"], "engine": name, "model": version, **rec})
                if i % 20 == 0 or i == len(todo):
                    print(f"  {i}/{len(todo)}  {time.time() - t0:.0f}s", flush=True)
            snap = mem.snapshot()
        write_meta(dataset, name, {"engine": name, "model": version, "fields": len(todo),
                                   "seconds": round(time.time() - t0, 1), "peak_rss_mb": snap})


def pct(x) -> str:
    return "   — " if x is None else f"{100 * x:5.1f}"


def ci(r: dict) -> str:
    return "" if not r.get("ci") else f"[{100 * r['ci'][0]:.0f}–{100 * r['ci'][1]:.0f}]"


def cmd_report(con, dataset: str, json_out: str | None, audit_out: str | None) -> None:
    fields = load_fields(con, dataset)
    reads = {e: r for e in (*OCR_NAMES, *VLM_NAMES) if (r := load_reads(dataset, e))}
    src = {s: sum(1 for f in fields if f["source"] == s) for s in ("printed", "handwritten", "stamp")}
    print(f"{dataset}: {len(fields)} fields with GT  (printed {src['printed']}, handwritten {src['handwritten']},"
          f" stamp {src['stamp']}; GT typed in after a wrong read: {sum(f['gt_origin'] == 'fix' for f in fields)})\n")

    summaries = {e: engine_summary(fields, r, e) for e, r in reads.items()}
    kinds = sorted({f["type"] for f in fields})
    print(f"{'engine':13} {'read':>8} {'exact%':>6} {'95% CI':>9} | {'print':>5} {'handw':>5} {'stamp':>5} | "
          + " ".join(f"{k[:6]:>6}" for k in kinds) + f" | {'ms/field':>8}  peak RSS MB (worker / llama)")
    for e, s in summaries.items():
        m = load_meta(dataset, e).get("peak_rss_mb", {})
        bs, bk = s["by_source"], s["by_kind"]
        print(f"{e:13} {s['read']:>3}/{s['applicable']:<4} {pct(s['overall']['rate'])} {ci(s['overall']):>9} | "
              + " ".join(pct(bs.get(x, {}).get("rate")) for x in ("printed", "handwritten", "stamp")) + " | "
              + " ".join(f"{pct(bk.get(k, {}).get('rate')):>6}" for k in kinds)
              + f" | {s['latency_ms_median'] or 0:8.0f}  {m.get('worker_rss_mb', '—')} / {m.get('vlm_rss_mb', '—')}")

    hybrids = {}
    print("\nhybrid (printed & sure → OCR; handwriting, stamps, choices, unsure → VLM)")
    for o in (x for x in OCR_NAMES if x in reads):
        for v in (x for x in VLM_NAMES if x in reads):
            for tau in TAUS:
                h = hybrid_summary(fields, reads[o], reads[v], tau)
                hybrids[f"{o}+{v}@{tau}"] = h
                print(f"  {o:7}+{v:12} tau {tau:4}  exact {pct(h['rate'])} {ci(h):>9}  VLM reads {pct(h['vlm_share'])}%")

    reviews = {}
    print("\nhuman review when a second engine disagrees (after-review rate assumes the person fixes every flagged field)")
    for final in (x for x in VLM_NAMES if x in reads):
        for check in (x for x in reads if x != final):
            r = review_summary(fields, reads[final], reads[check])
            reviews[f"{final}|{check}"] = r
            print(f"  use {final:12} check {check:12} sent {pct(r['sent_share'])}%  "
                  f"errors {r['errors']:3} caught {r['caught']:3}  error {pct(r['error_rate_before'])}% → "
                  f"{pct(r['error_rate_after_review'])}%")

    audit = audit_list(fields, reads)
    print(f"\naudit: {len(audit)} confirmed-read GT values where ≥2 other engines agree on another value")
    for a in audit:
        print(f"  {a['page_key']} {a['name']} ({a['type']}/{a['source']}): GT {a['gt']!r}  others {a['alt_key']!r} ×{a['agree']}")

    if json_out:
        with open(json_out, "w") as fh:
            json.dump({"dataset": dataset, "fields": len(fields), "engines": summaries, "hybrids": hybrids,
                       "reviews": reviews, "audit": audit,
                       "meta": {e: load_meta(dataset, e) for e in reads}}, fh, ensure_ascii=False, indent=1)
    if audit_out:
        with open(audit_out, "w") as fh:
            json.dump(audit, fh, ensure_ascii=False, indent=1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["fields", "run", "report"])
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--engines", default=",".join((*OCR_NAMES, *VLM_NAMES)))
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--audit")
    a = ap.parse_args()
    con = store.connect()
    if a.cmd == "fields":
        fs = load_fields(con, a.dataset)
        print(f"{len(fs)} fields; by kind {dict(sorted(__import__('collections').Counter(f['type'] for f in fs).items()))}")
    elif a.cmd == "run":
        cmd_run(con, a.dataset, [e.strip() for e in a.engines.split(",") if e.strip()], a.redo)
    else:
        cmd_report(con, a.dataset, a.json, a.audit)


if __name__ == "__main__":
    main()
