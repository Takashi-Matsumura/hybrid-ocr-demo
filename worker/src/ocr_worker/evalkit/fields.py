"""Field-level scoring: one engine's read of one template field against the person-made GT.

Each field is reduced to a comparison key that depends on its kind, applied to the GT and the
read alike:

- amount / count / other: the digits only ("¥1,200,000" and "1200000" agree)
- code: digits and Latin letters (letters in codes carry meaning)
- date: the date it means (和暦 and 西暦 resolved with the field's default era), so "5.6.28" and
  "令和5年6月28日" agree; when either side has no readable date, the digits are compared instead
- text / choice: the standard normalization (NFKC, hyphens, yen, spaces removed); for stamps the
  " / " the VLM puts between stamp lines is dropped too, since OCR returns no separators

A read is exact when the keys are equal. The character error rate (edit distance / GT key length)
is kept as a softer measure. Nothing here calls an engine.
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

from .dates import parse_date
from .normalize import normalize
from .numbers import num_key

DIGIT_KINDS = ("amount", "count", "other")
# kinds an OCR engine can be scored on: a choice field needs the circled option picked, which a
# transcription does not do, so OCR is reported as not applicable there
OCR_KINDS = ("amount", "count", "other", "code", "date", "text")


def field_key(value: str, kind: str, source: str = "printed", era_default: str | None = None) -> str:
    v = value or ""
    if kind in DIGIT_KINDS:
        return num_key(v, "amount")
    if kind == "code":
        return num_key(v, "code")
    if kind == "date":
        d = parse_date(v, era_default or "令和")
        if d.iso:
            return d.iso
        return num_key(v, "amount")
    t = normalize(v, "standard")
    if source == "stamp":
        t = t.replace("/", "")
    return t


@dataclass
class FieldScore:
    exact: bool
    cer: float | None  # None when the GT key is empty
    gt_key: str
    pred_key: str


def score_field(gt: str, pred: str, kind: str, source: str = "printed", era_default: str | None = None) -> FieldScore:
    g = field_key(gt, kind, source, era_default)
    p = field_key(pred, kind, source, era_default)
    if kind == "date" and not (parse_date(gt, era_default or "令和").iso and parse_date(pred, era_default or "令和").iso):
        # one side has no readable date: compare both as digits rather than a date with a digit string
        g, p = num_key(gt, "amount"), num_key(pred, "amount")
    cer = Levenshtein.distance(g, p) / len(g) if g else None
    return FieldScore(g == p, cer, g, p)


def hybrid_pick(source: str, ocr_conf: float | None, ocr_pred: str, tau: float) -> bool:
    """True when the hybrid sends this field to the VLM instead of keeping the OCR read.

    Handwriting and stamps always go to the VLM; printed fields go when OCR is unsure (no confidence,
    below tau) or read nothing.
    """
    if source != "printed":
        return True
    if not ocr_pred.strip() or ocr_conf is None:
        return True
    return ocr_conf < tau


__all__ = ["DIGIT_KINDS", "OCR_KINDS", "FieldScore", "field_key", "hybrid_pick", "score_field"]
