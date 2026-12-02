"""Smoke test through the common interface: same image, every OCR engine (+ VLM if up).

Usage: uv run python scripts/smoke_engines.py data/smoke/smoke.png [--vlm qwen3-vl-8b]
"""

from __future__ import annotations

import argparse
import json

from PIL import Image

from ocr_worker.engines import OCR_ENGINES, VLMEngine, make_ocr


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--engines", default=",".join(OCR_ENGINES))
    ap.add_argument("--vlm", default=None)
    a = ap.parse_args()
    img = Image.open(a.image).convert("RGB")

    for name in a.engines.split(","):
        eng = make_ocr(name)
        eng.read(img)  # warm-up (model load)
        r = eng.read(img)
        print(f"== {r.engine} / {r.model}: {r.latency_ms:.0f} ms, {len(r.lines)} lines")
        for ln in r.lines:
            bb = tuple(round(v) for v in ln.bbox) if ln.bbox else None
            nch = len(ln.chars) if ln.chars else 0
            print(f"  conf={ln.confidence}  chars={nch}  bbox={bb}  {ln.text}")
        # region read: second half of page
        rr = eng.read(img, (0, img.height / 2, img.width, img.height))
        print(
            f"  [region] {len(rr.lines)} lines, first bbox="
            f"{tuple(round(v) for v in rr.lines[0].bbox) if rr.lines else None}"
        )

    if a.vlm:
        v = VLMEngine(a.vlm)
        print(f"== vlm {a.vlm} (server has {v.check_loaded()})")
        r = v.read(img)
        print(
            f"  page {r.latency_ms:.0f} ms:",
            json.dumps([ln.text for ln in r.lines], ensure_ascii=False),
        )
        rr = v.reread(
            img,
            (80, 415, 432, 445),
            "数量: 1,200個 单価:￥18",
            "品名: ステンレスボルト M8×25",
            "小計: ¥21,600",
        )
        print(
            f"  reread {rr.latency_ms:.0f} ms: {rr.text!r} match={rr.matches_candidate} meanlp={rr.mean_logprob}"
        )


if __name__ == "__main__":
    main()
