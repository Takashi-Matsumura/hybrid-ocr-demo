"""Dump what each OCR engine *actually* returns (types, keys, confidence granularity).

Usage: uv run python scripts/probe_raw.py <engine> <image>
engine: paddle | rapid | vision
"""

from __future__ import annotations

import sys
import time


def short(v, n=6):
    try:
        seq = list(v)
    except TypeError:
        return repr(v)
    return f"{type(v).__name__} len={len(seq)} head={seq[:n]!r}"


def probe_paddle(path: str) -> None:
    from paddleocr import PaddleOCR

    ocr = PaddleOCR(
        lang="japan",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    t = time.perf_counter()
    res = ocr.predict(path)
    print(f"latency(first call incl. warmup) {1000 * (time.perf_counter() - t):.0f} ms")
    t = time.perf_counter()
    res = ocr.predict(path)
    print(f"latency(second call) {1000 * (time.perf_counter() - t):.0f} ms")
    r = res[0]
    keys = list(r.keys()) if hasattr(r, "keys") else dir(r)
    print("result keys:", keys)
    for k in (
        "rec_texts",
        "rec_scores",
        "rec_polys",
        "rec_boxes",
        "text_word",
        "text_word_region",
    ):
        if k in r:
            print(f"  {k}: {short(r[k], 3)}")
    print(
        "model names:",
        {k: r[k] for k in keys if "model" in k.lower()} if hasattr(r, "keys") else "",
    )
    for txt, sc in zip(r["rec_texts"], r["rec_scores"]):
        print(f"  {sc:.4f}  {txt}")


def probe_rapid(path: str) -> None:
    from rapidocr import RapidOCR
    from rapidocr.utils.typings import LangRec, ModelType, OCRVersion

    eng = RapidOCR(
        params={
            "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Det.ocr_version": OCRVersion.PPOCRV5,
            "Rec.lang_type": LangRec.CH,  # PP-OCRv5 "ch" rec covers JP kana/kanji
            "Det.model_type": ModelType.SERVER,
            "Rec.model_type": ModelType.SERVER,
        }
    )
    eng(path)
    t = time.perf_counter()
    out = eng(path, return_word_box=True)
    print(f"latency(second call) {1000 * (time.perf_counter() - t):.0f} ms")
    print("type:", type(out).__name__, "attrs:", [a for a in vars(out)])
    for a in vars(out):
        v = getattr(out, a)
        print(f"  {a}: {short(v, 2) if not isinstance(v, (int, float, str)) else v}")
    for txt, sc in zip(out.txts, out.scores):
        print(f"  {sc:.4f}  {txt}")


def probe_vision(path: str) -> None:
    from ocrmac import ocrmac

    for level in ("accurate", "fast"):
        t = time.perf_counter()
        ann = ocrmac.OCR(
            path, recognition_level=level, language_preference=["ja-JP"]
        ).recognize()
        print(
            f"[{level}] latency {1000 * (time.perf_counter() - t):.0f} ms, n={len(ann)}"
        )
        for txt, conf, bbox in ann:
            print(f"  {conf!r:>20}  {txt}   bbox={tuple(round(b, 3) for b in bbox)}")
        print("  distinct confidences:", sorted({c for _, c, _ in ann}))


if __name__ == "__main__":
    {"paddle": probe_paddle, "rapid": probe_rapid, "vision": probe_vision}[sys.argv[1]](
        sys.argv[2]
    )
