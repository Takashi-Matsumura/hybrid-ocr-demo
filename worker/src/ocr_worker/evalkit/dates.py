"""Japanese / Western calendar dates as written on forms, to a normalized Gregorian date.

The VLM transcribes a date as written ("令和5年6月30日", "R05年度", "5.6.28", "2023/6/30"); this
module decides which calendar it is in and converts it. Rules, in order:

- an era name or its initial (令和/R, 平成/H, 昭和/S, 大正/T) → Japanese calendar, that era
- a 4-digit year (1868 or later) → Western calendar
- an era followed by 4 or 6 digits without separators is YYMM(DD): "R0412" is 令和4年12月,
  "R041215" 令和4年12月15日 (codes on payment slips are printed this way)
- a 1-2 digit year without an era → Japanese calendar in the template's default era (forms that
  print "　年　月　日" leave the era implicit), or the Western year 20xx if the default is "西暦"

Years beyond an era's span (e.g. 平成35年) or dates before its start are kept but flagged.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date

ERAS: dict[str, tuple[int, date, date | None]] = {
    # name: (offset to Gregorian year, first day, last day)
    "令和": (2018, date(2019, 5, 1), None),
    "平成": (1988, date(1989, 1, 8), date(2019, 4, 30)),
    "昭和": (1925, date(1926, 12, 25), date(1989, 1, 7)),
    "大正": (1911, date(1912, 7, 30), date(1926, 12, 24)),
}
ERA_INITIAL = {"R": "令和", "H": "平成", "S": "昭和", "T": "大正"}
DEFAULT_ERAS = (*ERAS, "西暦")

_ERA = r"(?P<era>令和|平成|昭和|大正|[RHST](?=\s*[0-9元]))"
_SEP = r"(?:\s*年度?\s*|[./\-・])"  # symbol separators are tight: " / " splits stamp lines
_DATE = re.compile(
    _ERA + r"?\s*(?P<y>[0-9]{1,4}|元)"
    r"(?:" + _SEP + r"(?P<m>[0-9]{1,2})(?:(?:\s*月\s*|[./\-・])(?P<d>[0-9]{1,2})\s*日?)?\s*月?)?"
    r"(?P<fy>\s*年度)?"
)

# era + YYMM or YYMMDD with nothing between ("R0412"); an era year never has 4 digits, so this reading is safe
_COMPACT = re.compile(r"(?P<era>令和|平成|昭和|大正|[RHST])(?P<y>[0-9]{2})(?P<m>[0-9]{2})(?P<d>[0-9]{2})?(?![0-9])")


def _expand_compact(t: str) -> str:
    """Rewrite "R0412" as "R04年12月" (and "R041215" as "R04年12月15日") when the month is a month.

    Written out with 年/月 rather than dots, so a code part right after it ("R0412-01") is not read as the day.
    """

    def sub(m: re.Match) -> str:
        if not 1 <= int(m.group("m")) <= 12:
            return m.group(0)
        return f"{m.group('era')}{m.group('y')}年{m.group('m')}月" + (f"{m.group('d')}日" if m.group("d") else "")

    return _COMPACT.sub(sub, t)


@dataclass
class ParsedDate:
    calendar: str  # "wareki" (Japanese era) / "seireki" (Western) / "" when no date was found
    era: str | None  # 令和 etc. for wareki
    era_written: bool  # the era is printed on the form (False: taken from the default)
    year: int | None  # Gregorian year
    month: int | None
    day: int | None
    fiscal: bool  # 年度 (fiscal year)
    iso: str | None  # YYYY-MM-DD, YYYY-MM or YYYY
    warning: str | None

    def to_dict(self) -> dict:
        return asdict(self)


NONE = ParsedDate("", None, False, None, None, None, False, None, None)


def parse_date(text: str, default_era: str = "令和") -> ParsedDate:
    t = _expand_compact(unicodedata.normalize("NFKC", text or "").upper())
    # a stamp holds other numbers too ("領収1 / 5.6.7 / T-3"): take the most complete date
    ms = list(_DATE.finditer(t))
    if not ms:
        return NONE
    m = max(ms, key=lambda x: (x.group("d") is not None, x.group("m") is not None, x.group("era") is not None))
    era = m.group("era")
    era = ERA_INITIAL.get(era, era) if era else None
    y_raw = m.group("y")
    y = 1 if y_raw == "元" else int(y_raw)
    mo = int(m.group("m")) if m.group("m") else None
    d = int(m.group("d")) if m.group("d") else None
    fiscal = bool(m.group("fy")) or "年度" in t[m.start() : m.end() + 2]
    warning = None

    if era:
        cal, written, year = "wareki", True, ERAS[era][0] + y
        if y > 64:  # no era has lasted longer than 昭和 (64 years)
            warning = f"{era}{y}年は元号の年として大きすぎる"
    elif len(y_raw) == 4:
        cal, written, year = "seireki", False, y
        if year < 1868:
            warning = "西暦として古すぎる年"
    elif default_era == "西暦":
        cal, written, year = "seireki", False, 2000 + y
    else:
        era = default_era if default_era in ERAS else "令和"
        cal, written, year = "wareki", False, ERAS[era][0] + y

    if mo is not None and not 1 <= mo <= 12:
        return ParsedDate(cal, era, written, year, None, None, fiscal, str(year), f"月が範囲外（{mo}）")
    if d is not None:
        try:
            dt = date(year, mo or 1, d)
        except ValueError:
            return ParsedDate(cal, era, written, year, mo, None, fiscal, f"{year:04d}-{mo:02d}", f"日付として存在しない（{d}日）")
        iso = dt.isoformat()
    else:
        dt = date(year, mo or 1, 1)
        iso = f"{year:04d}-{mo:02d}" if mo else f"{year:04d}"
    if era and cal == "wareki":
        _, start, end = ERAS[era]
        last = date(year, mo or 12, d or 28) if mo else date(year, 12, 31)
        if (end and dt > end) or last < start:
            warning = f"{era}{y}年は{era}の期間外"
    return ParsedDate(cal, era, written, year, mo, d, fiscal, iso, warning)


__all__ = ["DEFAULT_ERAS", "ERAS", "ParsedDate", "parse_date"]
