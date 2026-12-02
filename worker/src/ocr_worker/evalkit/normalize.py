"""Text normalization applied to BOTH reference and hypothesis before comparison.

Each rule is a switch; profiles bundle them. The chosen config is stored with every
evaluation so numbers are always reported together with how text was normalized.

Rules (applied in this order):
  nfkc        Unicode NFKC: full-width ASCII -> half-width (Ａ１：（ -> A1:( ),
              half-width kana -> full-width, ￥(U+FFE5) -> ¥(U+00A5).
  yen         "1,000円" -> "¥1,000" and "\\" -> "¥" (JIS keyboards): treat
              currency notation as equivalent. Only affects a number followed by 円.
  hyphens     U+2010-2015, U+2212 (minus), U+FF0D, U+FE63 -> "-".
              The katakana long-vowel mark ー (U+30FC) is changed to "-" ONLY when
              both neighbours are ASCII letters/digits (e.g. "A－1"), never inside
              kana words such as "ボールペン".
  times       "×"/"✕" between ASCII alnum and "x"/"X" between digits -> "×".
  whitespace  "keep" | "collapse" (runs -> one space, trim) | "remove" (drop all).
              Japanese OCR inserts/drops spaces inconsistently; "remove" is default
              for the standard profile.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass

_HYPHENS = "‐‑‒–—―−－﹣"
_HYPHEN_RE = re.compile(f"[{_HYPHENS}]")
_LONG_VOWEL_ASCII_RE = re.compile(r"(?<=[A-Za-z0-9])ー(?=[A-Za-z0-9])")
_YEN_SUFFIX_RE = re.compile(r"([0-9][0-9,]*(?:\.[0-9]+)?)円")
_TIMES_RE = re.compile(r"(?<=[A-Za-z0-9])\s*[×✕]\s*(?=[A-Za-z0-9])")
_X_TIMES_RE = re.compile(r"(?<=[0-9])\s*[xX]\s*(?=[0-9])")
_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class NormConfig:
    nfkc: bool = True
    yen: bool = True
    hyphens: bool = True
    times: bool = True
    whitespace: str = "remove"  # keep | collapse | remove

    def to_dict(self) -> dict:
        return asdict(self)


PROFILES: dict[str, NormConfig] = {
    "strict": NormConfig(
        nfkc=False, yen=False, hyphens=False, times=False, whitespace="keep"
    ),
    "nfkc": NormConfig(
        nfkc=True, yen=False, hyphens=False, times=False, whitespace="collapse"
    ),
    "standard": NormConfig(),
}


def get_profile(name_or_cfg: str | NormConfig | dict) -> NormConfig:
    if isinstance(name_or_cfg, NormConfig):
        return name_or_cfg
    if isinstance(name_or_cfg, dict):
        return NormConfig(**name_or_cfg)
    return PROFILES[name_or_cfg]


def normalize(text: str, cfg: NormConfig | str = "standard") -> str:
    c = get_profile(cfg)
    s = text
    if c.nfkc:
        s = unicodedata.normalize("NFKC", s)
    if c.yen:
        s = s.replace("\\", "¥").replace("￥", "¥")
        s = _YEN_SUFFIX_RE.sub(r"¥\1", s)
    if c.hyphens:
        s = _HYPHEN_RE.sub("-", s)
        s = _LONG_VOWEL_ASCII_RE.sub("-", s)
    if c.times:
        s = _X_TIMES_RE.sub("×", s)
        s = _TIMES_RE.sub("×", s)
    if c.whitespace == "remove":
        s = _WS_RE.sub("", s)
    elif c.whitespace == "collapse":
        s = _WS_RE.sub(" ", s).strip()
    return s
