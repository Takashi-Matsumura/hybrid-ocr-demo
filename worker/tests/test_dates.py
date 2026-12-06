from ocr_worker.evalkit.dates import parse_date


def p(t, era="令和"):
    r = parse_date(t, era)
    return r.calendar, r.era, r.era_written, r.iso


def test_era_written():
    assert p("令和7年1月15日") == ("wareki", "令和", True, "2025-01-15")
    assert p("平成30年12月1日") == ("wareki", "平成", True, "2018-12-01")
    assert p("R7.1.15") == ("wareki", "令和", True, "2025-01-15")
    assert p("H31.4.30") == ("wareki", "平成", True, "2019-04-30")
    assert p("令和元年5月1日") == ("wareki", "令和", True, "2019-05-01")


def test_era_implicit_uses_default():
    assert p("7年2月20日") == ("wareki", "令和", False, "2025-02-20")
    assert p("7.2.20") == ("wareki", "令和", False, "2025-02-20")
    assert p("30.3.1", "平成") == ("wareki", "平成", False, "2018-03-01")
    assert p("25.3.1", "西暦") == ("seireki", None, False, "2025-03-01")


def test_western():
    assert p("2025年2月20日") == ("seireki", None, False, "2025-02-20")
    assert p("2025/2/20") == ("seireki", None, False, "2025-02-20")
    assert p("2025-02") == ("seireki", None, False, "2025-02")


def test_fiscal_year_and_full_width():
    r = parse_date("R07年度")
    assert (r.calendar, r.iso, r.fiscal) == ("wareki", "2025", True)
    assert p("令和７年１月１５日") == ("wareki", "令和", True, "2025-01-15")


def test_flags():
    assert parse_date("平成35年1月1日").warning
    assert parse_date("令和7年2月30日").warning
    assert parse_date("令和7年13月1日").warning
    assert parse_date("令和7年2月20日").warning is None
    assert parse_date("該当なし").calendar == ""


def test_stamp_text_picks_the_date():
    assert p("〇〇銀行 / 本店 / 7.2.20 / T-3") == ("wareki", "令和", False, "2025-02-20")
    assert p("領収1 / 7.2.20") == ("wareki", "令和", False, "2025-02-20")


def test_era_with_compact_yymm():
    d = parse_date("R0412")
    assert (d.era, d.year, d.month, d.day, d.iso, d.warning) == ("令和", 2022, 12, None, "2022-12", None)
    assert parse_date("R041215").iso == "2022-12-15"
    assert parse_date("H3104").iso == "2019-04"
    # inside a printed code the part after it is not taken as the day
    assert parse_date("03-10304495-R0412-01").iso == "2022-12"
    # not a month: left as it was, and flagged
    d = parse_date("R0499")
    assert d.month is None and d.warning
