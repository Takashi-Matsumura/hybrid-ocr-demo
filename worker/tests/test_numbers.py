from ocr_worker.evalkit.numbers import (
    best_window_distance,
    num_key,
    score_page,
    summarize,
)


def L(text, y, x=0):
    return {"text": text, "bbox": [x, y, x + 10, y + 10]}


def test_num_key_formats():
    assert num_key("令和7年1月15日", "date") == num_key("R7.1.15", "date") == "7115"
    assert num_key("¥２４,６８０円", "amount") == "24680"
    assert num_key("K-2", "code") == "K2"
    assert num_key("ab123c", "code") == "AB123C"


def test_boxed_amount_split_over_lines_is_found():
    lines = [L("合計", 0), L("3", 0, 20), L("4", 0, 40), L("5", 0, 60), L("0", 0, 80), L("0", 0, 100)]
    sc = score_page([{"type": "amount", "value": "34500", "source": "printed"}], lines)
    assert sc[0].found and sc[0].digit_errors == 0


def test_repeated_value_needs_each_occurrence():
    items = [{"type": "amount", "value": "52310", "source": "printed"}] * 2
    once = score_page(items, [L("52310", 0)])
    assert [x.found for x in once] == [True, False]
    twice = score_page(items, [L("52310", 0), L("52310", 20)])
    assert all(x.found for x in twice)


def test_short_keys_are_not_scored_and_errors_counted():
    sc = score_page(
        [{"type": "amount", "value": "0", "source": "printed"},
         {"type": "amount", "value": "908172", "source": "handwritten"}],
        [L("908173", 0)],
    )
    assert not sc[0].scored and sc[1].scored and not sc[1].found and sc[1].digit_errors == 1
    s = summarize(sc)
    assert s["items"] == 1 and s["unscored_short"] == 1 and abs(s["digit_error_rate"] - 1 / 6) < 1e-9


def test_best_window_distance():
    assert best_window_distance("123", "xx123yy") == 0
    assert best_window_distance("123", "1x3") == 1
    assert best_window_distance("12", "") == 2


def test_repeated_value_credits_printed_first():
    items = [{"type": "date", "value": "令和7年2月20日", "source": "handwritten"},
             {"type": "date", "value": "令和7年2月20日", "source": "printed"}]
    sc = score_page(items, [L("令和7年2月20日", 0)])
    assert [x.found for x in sc] == [False, True]


def test_text_items_are_kept_but_not_scored():
    sc = score_page([{"type": "text", "value": "ABC123", "source": "printed"}], [L("ABC123", 0)])
    assert not sc[0].scored


def test_choice_options_are_cleaned():
    from ocr_worker.engines.vlm import _clean_options

    assert _clean_options([" A ", "B", "A", "", "なし", 3]) == ["A", "B", "3"]
    assert _clean_options("A,B") == []
