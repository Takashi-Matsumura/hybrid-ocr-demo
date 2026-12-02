"""Evaluation metrics. All functions take already-normalized strings unless noted.

Definitions
-----------
CER  = (S + D + I) / N  over a page, where the page text is the lines in reading
       order joined by "\\n"; N excludes "\\n", and edit operations that only touch
       "\\n" are not counted (line-break differences are not character errors).

Degradation / improvement (baseline -> candidate, e.g. OCR -> hybrid):
  For every reference character r_i, mark it *correct* in a hypothesis when the
  character-level alignment maps it via an ``equal`` op.
    degradation_rate = |{i: base correct, cand wrong}| / |{i: base correct}|
    improvement_rate = |{i: base wrong,  cand correct}| / |{i: base wrong}|
  Insertions (hypothesis characters with no reference counterpart) are not tied to a
  reference position, so they are reported separately as ``ins_base``/``ins_cand``;
  ``hallucinated_ins`` = max(0, ins_cand - ins_base).

Field exact match: a field value (a substring of one reference line) is correct when
every character of its span aligns ``equal`` and nothing is inserted inside the span.
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein

NL = "\n"


@dataclass
class Alignment:
    ref: str
    hyp: str
    ref_ok: list[bool]  # per ref char: aligned equal
    ins_after: list[int]  # per ref gap (len(ref)+1): # hyp chars inserted before ref[i]
    subs: int
    dels: int
    ins: int

    @property
    def n_ref(self) -> int:
        return sum(1 for ch in self.ref if ch != NL)

    @property
    def errors(self) -> int:
        return self.subs + self.dels + self.ins


def align(ref: str, hyp: str) -> Alignment:
    ref_ok = [False] * len(ref)
    ins_gap = [0] * (len(ref) + 1)
    s = d = i = 0
    for op in Levenshtein.opcodes(ref, hyp):
        r0, r1, h0, h1 = op.src_start, op.src_end, op.dest_start, op.dest_end
        if op.tag == "equal":
            for k in range(r0, r1):
                ref_ok[k] = True
        elif op.tag == "replace":
            for k in range(r1 - r0):
                rc, hc = ref[r0 + k], hyp[h0 + k]
                if rc == NL and hc == NL:
                    continue
                if rc == NL:  # hyp char where ref had a line break -> insertion
                    i += 1
                    ins_gap[r0 + k] += 1
                elif hc == NL:  # ref char lost to a line break -> deletion
                    d += 1
                else:
                    s += 1
        elif op.tag == "delete":
            d += sum(1 for k in range(r0, r1) if ref[k] != NL)
        elif op.tag == "insert":
            n = sum(1 for k in range(h0, h1) if hyp[k] != NL)
            i += n
            ins_gap[r0] += n
    return Alignment(ref, hyp, ref_ok, ins_gap, s, d, i)


def cer(ref: str, hyp: str) -> float:
    a = align(ref, hyp)
    return a.errors / a.n_ref if a.n_ref else (0.0 if not a.ins else 1.0)


@dataclass
class ChangeStats:
    base_correct: int
    base_wrong: int
    degraded: int  # base correct -> cand wrong
    improved: int  # base wrong -> cand correct
    ins_base: int
    ins_cand: int

    @property
    def degradation_rate(self) -> float | None:
        return self.degraded / self.base_correct if self.base_correct else None

    @property
    def improvement_rate(self) -> float | None:
        return self.improved / self.base_wrong if self.base_wrong else None

    @property
    def hallucinated_ins(self) -> int:
        return max(0, self.ins_cand - self.ins_base)

    def __add__(self, o: ChangeStats) -> ChangeStats:
        return ChangeStats(
            *(getattr(self, f) + getattr(o, f) for f in self.__dataclass_fields__)
        )

    def to_dict(self) -> dict:
        return {
            **{f: getattr(self, f) for f in self.__dataclass_fields__},
            "degradation_rate": self.degradation_rate,
            "improvement_rate": self.improvement_rate,
            "hallucinated_ins": self.hallucinated_ins,
        }


def change_stats(ref: str, base: str, cand: str) -> ChangeStats:
    a, b = align(ref, base), align(ref, cand)
    bc = bw = deg = imp = 0
    for k, ch in enumerate(ref):
        if ch == NL:
            continue
        if a.ref_ok[k]:
            bc += 1
            if not b.ref_ok[k]:
                deg += 1
        else:
            bw += 1
            if b.ref_ok[k]:
                imp += 1
    return ChangeStats(bc, bw, deg, imp, a.ins, b.ins)


def field_correct(a: Alignment, start: int, end: int) -> bool:
    """Span [start, end) of the reference aligned exactly (no edits, no inner inserts)."""
    if start >= end:
        return False
    if not all(a.ref_ok[start:end]):
        return False
    return all(a.ins_after[k] == 0 for k in range(start + 1, end))
