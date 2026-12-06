from ocr_worker.engines.vlm import apply_struck, drop_struck


def test_drop_struck_removes_struck_word_left_in_value():
    assert drop_struck("自動車税 その他収入", "自動車税") == "その他収入"


def test_drop_struck_keeps_value_without_struck_text():
    assert drop_struck("その他収入", "自動車税") == "その他収入"
    assert drop_struck("その他収入", "") == "その他収入"


def test_text_field_struck_is_removed_from_value():
    assert apply_struck("自動車税 その他収入", "自動車税", "text") == ("その他収入", "自動車税")


def test_amount_field_drops_neighbour_row_text_from_struck():
    # the row above slipped into the crop; nothing in the amount was struck
    assert apply_struck("1200000", "自動車税 その他収入", "amount") == ("1200000", "")


def test_amount_field_keeps_struck_digits_but_never_edits_value():
    assert apply_struck("15000", "5", "amount") == ("15000", "5")
    assert apply_struck("15000", "12000", "amount") == ("15000", "12000")


def test_stamp_bbox_widens_by_longer_side_and_clamps():
    from ocr_worker.engines.vlm import stamp_bbox

    assert stamp_bbox((100, 100, 200, 150), 1000, 1000) == (60, 60, 240, 190)
    assert stamp_bbox((10, 10, 110, 60), 150, 1000) == (0, 0, 150, 100)
