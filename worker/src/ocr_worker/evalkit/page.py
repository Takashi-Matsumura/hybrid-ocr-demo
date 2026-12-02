"""Page-level evaluation: reading order, page text, fields, line matching for calibration."""

from __future__ import annotations

from dataclasses import dataclass

from .metrics import NL, Alignment, align, change_stats, field_correct
from .normalize import NormConfig, normalize

BBox = tuple[float, float, float, float]


def reading_order(lines: list[dict]) -> list[dict]:
    """Sort lines with bboxes top-to-bottom, then left-to-right within a row.

    Lines without a bbox (page-level VLM output) keep their given order.
    A line joins the current row when its vertical centre lies inside the row's
    first line's vertical extent.
    """
    if not lines or any(ln.get("bbox") is None for ln in lines):
        return list(lines)
    rest = sorted(lines, key=lambda ln: (ln["bbox"][1] + ln["bbox"][3]) / 2)
    rows: list[list[dict]] = []
    for ln in rest:
        cy = (ln["bbox"][1] + ln["bbox"][3]) / 2
        if rows and rows[-1][0]["bbox"][1] <= cy <= rows[-1][0]["bbox"][3]:
            rows[-1].append(ln)
        else:
            rows.append([ln])
    return [ln for row in rows for ln in sorted(row, key=lambda x: x["bbox"][0])]


def page_text(lines: list[dict], norm: NormConfig | str) -> str:
    return NL.join(normalize(ln["text"], norm) for ln in reading_order(lines))


@dataclass
class FieldSpan:
    name: str
    value: str
    start: int
    end: int


def ref_text_and_fields(
    gt_lines: list[dict], norm: NormConfig | str
) -> tuple[str, list[FieldSpan]]:
    """GT lines are already in reading order (as rendered). Field spans index the joined text."""
    parts, spans, off = [], [], 0
    for ln in gt_lines:
        t = normalize(ln["text"], norm)
        for name, val in (ln.get("fields") or {}).items():
            v = normalize(val, norm)
            k = t.find(v)
            if k >= 0 and v:
                spans.append(FieldSpan(name, v, off + k, off + k + len(v)))
        parts.append(t)
        off += len(t) + 1
    return NL.join(parts), spans


@dataclass
class PageEval:
    n_ref: int
    errors: int
    subs: int
    dels: int
    ins: int
    fields_total: int
    fields_correct: int
    field_results: list[
        dict
    ]  # [{name, value, ok}] (names may repeat, e.g. line_amount)

    @property
    def cer(self) -> float | None:
        return self.errors / self.n_ref if self.n_ref else None

    def to_dict(self) -> dict:
        return {**self.__dict__, "cer": self.cer}


def evaluate_page(
    gt_lines: list[dict], hyp_lines: list[dict], norm: NormConfig | str
) -> tuple[PageEval, Alignment]:
    ref, spans = ref_text_and_fields(gt_lines, norm)
    hyp = page_text(hyp_lines, norm)
    a = align(ref, hyp)
    fr = [
        {"name": s.name, "value": s.value, "ok": field_correct(a, s.start, s.end)}
        for s in spans
    ]
    return (
        PageEval(
            a.n_ref,
            a.errors,
            a.subs,
            a.dels,
            a.ins,
            len(spans),
            sum(f["ok"] for f in fr),
            fr,
        ),
        a,
    )


def page_change(
    gt_lines: list[dict],
    base_lines: list[dict],
    cand_lines: list[dict],
    norm: NormConfig | str,
):
    ref, _ = ref_text_and_fields(gt_lines, norm)
    return change_stats(ref, page_text(base_lines, norm), page_text(cand_lines, norm))


def _iou_y(a: BBox, b: BBox) -> float:
    """Overlap measured mostly by vertical extent (lines are horizontal strips)."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    if ix <= 0 or iy <= 0:
        return 0.0
    hy = min(a[3] - a[1], b[3] - b[1])
    return iy / hy if hy > 0 else 0.0


def match_lines_to_gt(
    hyp_lines: list[dict], gt_lines: list[dict], min_overlap: float = 0.5
) -> list[int | None]:
    """For each hypothesis line with a bbox, the index of the GT line it covers (or None)."""
    out: list[int | None] = []
    for h in hyp_lines:
        hb = h.get("bbox")
        if hb is None:
            out.append(None)
            continue
        best, bi = 0.0, None
        for i, g in enumerate(gt_lines):
            ov = _iou_y(hb, g["bbox"])
            if ov > best:
                best, bi = ov, i
        out.append(bi if best >= min_overlap else None)
    return out


def match_lines_by_text(
    hyp_lines: list[dict],
    gt_lines: list[dict],
    norm: NormConfig | str = "standard",
    min_sim: float = 0.5,
) -> list[int | None]:
    """For outputs without bboxes (page-level VLM): best GT line by normalized similarity."""
    from rapidfuzz.distance import Levenshtein

    gts = [normalize(g["text"], norm) for g in gt_lines]
    out: list[int | None] = []
    for h in hyp_lines:
        t = normalize(h["text"], norm)
        best, bi = 0.0, None
        for i, g in enumerate(gts):
            s = Levenshtein.normalized_similarity(t, g)
            if s > best:
                best, bi = s, i
        out.append(bi if best >= min_sim else None)
    return out
