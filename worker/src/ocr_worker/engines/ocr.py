"""OCR engines: PaddleOCR (PaddlePaddle runtime), RapidOCR (ONNX), Apple Vision.

Confidence granularity (measured with scripts/probe_raw.py, see README):
- paddle: line-level, continuous
- rapid:  line-level + char-level (return_word_box=True)
- vision: line-level, coarse; observed values only {0.3, 0.5, 1.0}
  (language_preference=["ja-JP"] is required, otherwise it reads as English)
"""

from __future__ import annotations

import os
import tempfile
from functools import cached_property

import numpy as np
from PIL import Image

from .base import BBox, Char, Line, ReadResult, Timer, crop_region, shift_bbox


def _poly_to_bbox(poly) -> BBox:
    a = np.asarray(poly, dtype=float).reshape(-1, 2)
    return (
        float(a[:, 0].min()),
        float(a[:, 1].min()),
        float(a[:, 0].max()),
        float(a[:, 1].max()),
    )


class PaddleEngine:
    name = "paddle"
    model = "PP-OCRv5_server (paddlepaddle)"

    @cached_property
    def _ocr(self):
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import PaddleOCR

        return PaddleOCR(
            lang="japan",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )

    def read(self, image: Image.Image, region: BBox | None = None) -> ReadResult:
        crop, off = crop_region(image, region)
        arr = np.asarray(crop.convert("RGB"))[:, :, ::-1].copy()  # BGR
        ocr = self._ocr
        with Timer() as t:
            r = ocr.predict(arr)[0]
        lines = [
            Line(
                text=txt,
                bbox=shift_bbox(_poly_to_bbox(poly), off),
                confidence=float(sc),
            )
            for txt, sc, poly in zip(
                r["rec_texts"], r["rec_scores"], r["rec_polys"], strict=True
            )
        ]
        return ReadResult(
            lines=lines, latency_ms=t.ms, engine=self.name, model=self.model
        )


class RapidEngine:
    name = "rapid"
    model = "PP-OCRv5_server (onnxruntime)"

    @cached_property
    def _ocr(self):
        from rapidocr import RapidOCR
        from rapidocr.utils.typings import LangRec, ModelType, OCRVersion

        return RapidOCR(
            params={
                "Det.ocr_version": OCRVersion.PPOCRV5,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.lang_type": LangRec.CH,
                "Det.model_type": ModelType.SERVER,
                "Rec.model_type": ModelType.SERVER,
                "Global.log_level": "warning",
            }
        )

    def read(self, image: Image.Image, region: BBox | None = None) -> ReadResult:
        crop, off = crop_region(image, region)
        arr = np.asarray(crop.convert("RGB"))[:, :, ::-1].copy()
        ocr = self._ocr
        with Timer() as t:
            out = ocr(arr, return_word_box=True)
        lines: list[Line] = []
        if out.txts:
            words = out.word_results or [()] * len(out.txts)
            for txt, sc, box, wr in zip(
                out.txts, out.scores, out.boxes, words, strict=True
            ):
                chars = [
                    Char(
                        text=c,
                        confidence=float(cs),
                        bbox=shift_bbox(_poly_to_bbox(cb), off),
                    )
                    for c, cs, cb in wr
                ]
                lines.append(
                    Line(
                        text=txt,
                        bbox=shift_bbox(_poly_to_bbox(box), off),
                        confidence=float(sc),
                        chars=chars or None,
                    )
                )
        return ReadResult(
            lines=lines, latency_ms=t.ms, engine=self.name, model=self.model
        )


class VisionEngine:
    name = "vision"
    model = "Apple Vision VNRecognizeTextRequest (accurate)"

    def read(self, image: Image.Image, region: BBox | None = None) -> ReadResult:
        from ocrmac import ocrmac

        crop, off = crop_region(image, region)
        W, H = crop.size
        # ocrmac accepts a path or PIL image; use a temp PNG for determinism
        with tempfile.NamedTemporaryFile(suffix=".png") as f:
            crop.convert("RGB").save(f.name)
            with Timer() as t:
                ann = ocrmac.OCR(
                    f.name, recognition_level="accurate", language_preference=["ja-JP"]
                ).recognize()
        lines = []
        for txt, conf, (x, y, w, h) in ann:
            # normalized, origin bottom-left; (x, y) is the box's bottom-left corner
            bb = (x * W, (1 - y - h) * H, (x + w) * W, (1 - y) * H)
            lines.append(
                Line(text=txt, bbox=shift_bbox(bb, off), confidence=float(conf))
            )
        return ReadResult(
            lines=lines, latency_ms=t.ms, engine=self.name, model=self.model
        )
