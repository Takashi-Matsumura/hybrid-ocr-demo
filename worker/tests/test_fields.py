from ocr_worker.evalkit.fields import field_key, hybrid_pick, score_field


def test_amount_digits_only():
    assert score_field("1200000", "¥1,200,000", "amount").exact
    assert not score_field("2000000", "1200000", "amount").exact


def test_date_compares_the_date_meant():
    assert score_field("5.6.28", "令和5年6月28日", "date").exact
    assert score_field("R0412", "令和4年12月", "date").exact
    assert not score_field("5.6.28", "5.6.29", "date").exact
    # no readable date on one side: digits compared
    assert score_field("令和 年 月 日", "", "date").exact


def test_date_uses_the_fields_default_era():
    assert score_field("30.4.1", "H30.4.1", "date", era_default="平成").exact
    assert not score_field("30.4.1", "H30.4.1", "date", era_default="令和").exact


def test_code_keeps_letters():
    assert score_field("R0712-K2", "r0712 k2", "code").exact
    assert not score_field("R0712", "0712", "code").exact


def test_text_normalized_and_stamp_separators_dropped():
    assert score_field("沖縄県 会計管理者", "沖縄県会計管理者", "text").exact
    assert score_field("領収1 / 5.6.7 / 沖縄銀行", "領収1 5.6.7 沖縄銀行", "text", source="stamp").exact
    assert not score_field("a / b", "ab", "text", source="printed").exact


def test_cer():
    s = score_field("12345", "12346", "amount")
    assert s.cer == 0.2
    assert score_field("", "x", "text").cer is None
    assert field_key("", "amount") == ""


def test_hybrid_pick():
    assert hybrid_pick("handwritten", 0.99, "123", 0.9)
    assert hybrid_pick("printed", None, "123", 0.9)
    assert hybrid_pick("printed", 0.5, "123", 0.9)
    assert hybrid_pick("printed", 0.99, " ", 0.9)
    assert not hybrid_pick("printed", 0.95, "123", 0.9)
