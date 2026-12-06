"""Numeric-field scoring: does a method's page output contain each GT number?

A GT item is reduced to a comparison key:
- amount / count / date / other: the digits only (era words, separators, ¥, 円, 年 月 日 are
  formatting; "令和7年1月15日" and "R7.1.15" both give "7115")
- code: digits and Latin letters (letters in codes such as R0712 or K-2 carry meaning)

A page output is reduced the same way, line by line in reading order, and joined without
separators, because OCR often splits a boxed amount (one digit per cell) into several lines.
An item counts as read when its key occurs in that stream; a value that appears k times
in the GT of a page must occur k times. Keys shorter than MIN_LEN are too ambiguous to find
in a page ("0", "5") and are reported separately, not scored.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .page import reading_order

TYPES = ("amount", "date", "code", "count", "other", "text")  # text: kept in GT, never scored
SOURCES = ("printed", "handwritten", "stamp")
MIN_LEN = 3

_DIGITS = re.compile(r"[^0-9]")
_ALNUM = re.compile(r"[^0-9A-Z]")


def num_key(text: str, kind: str) -> str:
    t = unicodedata.normalize("NFKC", text).upper()
    return (_ALNUM if kind == "code" else _DIGITS).sub("", t)


def page_streams(lines: list[dict]) -> dict[str, str]:
    """Reading-order stream of the page output, one per key flavour."""
    ordered = reading_order(lines)
    return {
        "digits": "".join(num_key(ln["text"], "amount") for ln in ordered),
        "alnum": "".join(num_key(ln["text"], "code") for ln in ordered),
    }


def best_window_distance(key: str, stream: str) -> int:
    """Smallest edit distance between key and any substring of stream (len(key) if empty)."""
    if not stream:
        return len(key)
    # classic approximate substring match: free start / end in the stream
    prev = [0] * (len(stream) + 1)
    for i, ch in enumerate(key, 1):
        cur = [i] + [0] * len(stream)
        for j, sc in enumerate(stream, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ch != sc))
        prev = cur
    return min(prev)


@dataclass
class ItemScore:
    id: str
    type: str
    source: str
    key: str
    scored: bool
    found: bool
    digit_errors: int  # edit distance to the closest substring (0 when found)
    found_in_line: bool = False  # strict: the key occurs inside a single output line


def score_page(items: list[dict], lines: list[dict]) -> list[ItemScore]:
    streams = page_streams(lines)
    line_keys = {
        "digits": [num_key(ln["text"], "amount") for ln in lines],
        "alnum": [num_key(ln["text"], "code") for ln in lines],
    }
    out: list[ItemScore | None] = [None] * len(items)
    used: dict[tuple[str, str], int] = {}
    used_line: dict[tuple[str, str], int] = {}
    # when a repeated value is read fewer times than the GT has it, credit printed items first,
    # then stamps, then handwriting (without bboxes we cannot tell which copy was read)
    order = sorted(range(len(items)), key=lambda i: SOURCES.index(items[i]["source"]) if items[i]["source"] in SOURCES else 9)
    for idx in order:
        it = items[idx]
        key = num_key(it["value"], it["type"])
        flavour = "alnum" if it["type"] == "code" else "digits"
        stream = streams[flavour]
        scored = len(key) >= MIN_LEN and it["type"] != "text"
        k = (flavour, key)
        have = stream.count(key) if key else 0
        found = have > used.get(k, 0)
        if found:
            used[k] = used.get(k, 0) + 1
        dist = 0 if found else best_window_distance(key, stream)
        have_line = sum(lk.count(key) for lk in line_keys[flavour]) if key else 0
        in_line = have_line > used_line.get(k, 0)
        if in_line:
            used_line[k] = used_line.get(k, 0) + 1
        out[idx] = ItemScore(it.get("id", ""), it["type"], it["source"], key, scored, found, dist, in_line)
    return [x for x in out if x is not None]


def summarize(scores: list[ItemScore]) -> dict:
    s = [x for x in scores if x.scored]
    n = len(s)
    chars = sum(len(x.key) for x in s)
    return {
        "items": n,
        "found": sum(x.found for x in s),
        "exact_rate": (sum(x.found for x in s) / n) if n else None,
        "line_rate": (sum(x.found_in_line for x in s) / n) if n else None,
        "digit_error_rate": (sum(x.digit_errors for x in s) / chars) if chars else None,
        "unscored_short": sum(1 for x in scores if not x.scored),
    }


__all__ = [
    "MIN_LEN",
    "SOURCES",
    "TYPES",
    "ItemScore",
    "best_window_distance",
    "num_key",
    "page_streams",
    "score_page",
    "summarize",
]
