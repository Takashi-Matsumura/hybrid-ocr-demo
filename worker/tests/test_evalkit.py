import pytest

from ocr_worker.evalkit import (
    align,
    cer,
    change_stats,
    evaluate_page,
    normalize,
    page_change,
    reading_order,
)


def naive_lev(a: str, b: str) -> int:
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, dp[0] = dp[0], i
        for j, cb in enumerate(b, 1):
            prev, dp[j] = dp[j], min(dp[j] + 1, dp[j - 1] + 1, prev + (ca != cb))
    return dp[-1]


# ---------- normalization ----------


@pytest.mark.parametrize(
    "src,expected",
    [
        ("合計：￥１，０００", "合計:¥1,000"),
        ("1,000円", "¥1,000"),
        ("A－1029", "A-1029"),
        ("A‐1029", "A-1029"),
        ("Aー1029", "A-1029"),  # long-vowel mark between ASCII -> hyphen
        ("ボールペン", "ボールペン"),  # but never inside kana words
        ("M8x25", "M8×25"),
        ("M8 × 25", "M8×25"),
        ("数量: 1,200個  単価", "数量:1,200個単価"),
        ("ｶﾀｶﾅ", "カタカナ"),
    ],
)
def test_normalize_standard(src, expected):
    assert normalize(src, "standard") == expected


def test_normalize_strict_is_identity():
    s = "合計：￥１，０００ 円"
    assert normalize(s, "strict") == s


def test_normalize_does_not_unify_lookalike_kanji():
    # 単 (JP) vs 单 (simplified) must stay distinct: that's a real OCR error
    assert normalize("単価", "standard") != normalize("单価", "standard")


# ---------- alignment / CER ----------


@pytest.mark.parametrize(
    "ref,hyp",
    [
        ("abcd", "abcd"),
        ("abcd", "axcd"),
        ("abcd", "abd"),
        ("abcd", "abxcd"),
        ("請求書", "請求"),
        ("", "x"),
    ],
)
def test_errors_match_naive_levenshtein(ref, hyp):
    a = align(ref, hyp)
    assert a.errors == naive_lev(ref, hyp)


def test_cer_basic():
    assert cer("abcd", "abcd") == 0
    assert cer("abcd", "axcd") == 0.25
    assert cer("ab", "abcd") == 1.0  # insertions can push CER to/over 1


def test_newlines_not_counted():
    # an extra line break (line split) is not a character error
    assert cer("ab\ncd", "ab\nc\nd") == 0
    assert align("ab\ncd", "abcd").errors == 0
    assert align("ab\ncd", "ab\ncd").n_ref == 4


# ---------- degradation / improvement ----------


def test_change_stats_improve_and_degrade():
    ref = "単価18"
    ocr = "单価18"  # 1 wrong
    vlm = "単価16"  # fixes 単, breaks 8
    st = change_stats(ref, ocr, vlm)
    assert (st.base_correct, st.base_wrong) == (3, 1)
    assert st.improved == 1
    assert st.degraded == 1
    assert st.degradation_rate == pytest.approx(1 / 3)
    assert st.improvement_rate == 1.0


def test_change_stats_hallucinated_insertion():
    st = change_stats("合計1000", "合計1000", "合計金額1000")
    assert st.degraded == 0
    assert st.hallucinated_ins == 2


def test_change_stats_identity():
    st = change_stats("abc", "abc", "abc")
    assert st.degraded == 0 and st.improved == 0 and st.degradation_rate == 0


# ---------- page-level ----------

GT = [
    {"text": "請求書", "bbox": [0, 0, 100, 30], "fields": {}},
    {
        "text": "合計金額: ¥23,760-",
        "bbox": [0, 50, 300, 80],
        "fields": {"total": "¥23,760"},
    },
    {
        "text": "請求日: 2026年11月30日",
        "bbox": [0, 100, 300, 130],
        "fields": {"date": "2026年11月30日"},
    },
]


def test_reading_order_rows_and_columns():
    lines = [
        {"text": "C", "bbox": [0, 100, 50, 130]},
        {"text": "B", "bbox": [200, 2, 250, 28]},
        {"text": "A", "bbox": [0, 0, 50, 30]},
    ]
    assert [x["text"] for x in reading_order(lines)] == ["A", "B", "C"]


def test_reading_order_keeps_order_without_bbox():
    lines = [{"text": "z", "bbox": None}, {"text": "a", "bbox": None}]
    assert [x["text"] for x in reading_order(lines)] == ["z", "a"]


def test_evaluate_page_fields():
    hyp = [
        {"text": "請求書", "bbox": [0, 0, 100, 30]},
        {
            "text": "合計金額：￥23,760-",
            "bbox": [0, 50, 300, 80],
        },  # full-width -> normalized OK
        {"text": "請求日: 2026年11月3O日", "bbox": [0, 100, 300, 130]},  # O for 0
    ]
    pe, _ = evaluate_page(GT, hyp, "standard")
    res = {f["name"]: f["ok"] for f in pe.field_results}
    assert res == {"total": True, "date": False}
    assert pe.errors == 1


def test_field_with_inner_insertion_is_wrong():
    hyp = [
        dict(GT[0]),
        {"text": "合計金額: ¥23,7760-", "bbox": GT[1]["bbox"]},
        dict(GT[2]),
    ]
    pe, _ = evaluate_page(GT, hyp, "standard")
    assert {f["name"]: f["ok"] for f in pe.field_results}["total"] is False


def test_page_change_uses_reading_order():
    base = [{"text": t["text"], "bbox": t["bbox"]} for t in GT]
    cand = list(reversed(base))  # same lines, shuffled; reading order restores
    st = page_change(GT, base, cand, "standard")
    assert st.degraded == 0
