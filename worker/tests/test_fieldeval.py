import json

from ocr_worker import store
from ocr_worker.fieldeval import (
    applicable,
    audit_list,
    engine_summary,
    hybrid_summary,
    load_fields,
    review_summary,
    wilson,
)


def _field(key, gt, type_="amount", source="printed", origin="ok"):
    return {"key": key, "page_key": "p", "name": key, "type": type_, "source": source, "gt": gt,
            "gt_origin": origin, "gt_model": "qwen3-vl-8b", "era_default": None}


def _reads(**preds):
    return {k: {"pred": v[0], "conf": v[1] if len(v) > 1 else None, "latency_ms": 10.0} for k, v in preds.items()}


def test_load_fields_takes_gt_items_of_done_pages(tmp_path):
    con = store.connect(tmp_path / "t.db")
    con.execute("INSERT INTO datasets(id, name, source, path, created_at) VALUES(1, 'ds', 'real', '/x', 0)")
    con.execute("INSERT INTO pages(id, dataset_id, page_key, image_path, width, height) VALUES(5, 1, 's1', '/x.png', 10, 10)")
    fields = [
        {"id": "f1", "name": "金額", "type": "amount", "source": "printed", "bbox": [0, 0, 1, 1],
         "last": {"value": "100", "model": "qwen3-vl-8b", "ok": True}},
        {"id": "f2", "name": "日付", "type": "date", "source": "stamp", "bbox": [0, 0, 1, 1],
         "last": {"value": "x", "model": "qwen3-vl-8b", "ok": False, "fix": "5.6.7"}},
        {"id": "f3", "name": "未判定", "type": "amount", "source": "printed", "bbox": [0, 0, 1, 1], "last": None},
    ]
    con.execute("INSERT INTO form_templates(id, name, ref_page_id, fields_json, created_at, updated_at) VALUES(9, 't', 5, ?, 0, 0)",
                (json.dumps(fields),))
    items = [{"id": "tpl9-f1", "value": "100"}, {"id": "tpl9-f2", "value": "5.6.7"}, {"id": "n1", "value": "typed"}]
    con.execute("INSERT INTO numeric_gt_human(page_id, items_json, done, updated_at) VALUES(5, ?, 1, 0)", (json.dumps(items),))
    fs = load_fields(con, "ds")
    assert [(f["key"], f["gt"], f["gt_origin"]) for f in fs] == [("9:f1", "100", "ok"), ("9:f2", "5.6.7", "fix")]
    con.execute("UPDATE numeric_gt_human SET done=0")
    assert load_fields(con, "ds") == []


def test_wilson_bounds():
    lo, hi = wilson(80, 100)
    assert 0.70 < lo < 0.72 and 0.86 < hi < 0.88
    assert wilson(0, 0) is None


def test_ocr_not_scored_on_choice():
    assert not applicable("rapid", _field("a", "現", "choice"))
    assert applicable("qwen3-vl-8b", _field("a", "現", "choice"))


def test_engine_summary_by_source():
    fs = [_field("a", "100"), _field("b", "200", source="handwritten")]
    s = engine_summary(fs, _reads(a=("100",), b=("700",)), "qwen3-vl-8b")
    assert s["overall"]["ok"] == 1 and s["by_source"]["printed"]["rate"] == 1.0
    assert s["by_source"]["handwritten"]["rate"] == 0.0


def test_hybrid_keeps_sure_printed_ocr_and_sends_the_rest():
    fs = [_field("a", "100"), _field("b", "200"), _field("c", "300", source="handwritten"), _field("d", "現", "choice")]
    ocr = _reads(a=("100", 0.99), b=("208", 0.5), c=("800", 0.99))
    vlm = _reads(a=("999",), b=("200",), c=("300",), d=("現",))
    h = hybrid_summary(fs, ocr, vlm, 0.9)
    assert (h["ok"], h["n"], h["vlm_share"]) == (4, 4, 0.75)


def test_review_catches_errors_where_engines_disagree():
    fs = [_field("a", "100"), _field("b", "200"), _field("c", "300")]
    final = _reads(a=("100",), b=("208",), c=("308",))
    check = _reads(a=("100",), b=("200",), c=("308",))  # c: both wrong the same way, not caught
    r = review_summary(fs, final, check)
    assert (r["sent"], r["errors"], r["caught"]) == (1, 2, 1)
    assert abs(r["error_rate_after_review"] - 1 / 3) < 1e-9


def test_audit_flags_confirmed_gt_that_others_agree_against():
    fs = [_field("a", "100"), _field("b", "200", origin="fix")]
    reads = {
        "qwen3-vl-8b": _reads(a=("100",), b=("200",)),
        "gemma-4-12b": _reads(a=("180",), b=("280",)),
        "rapid": _reads(a=("180",), b=("280",)),
    }
    out = audit_list(fs, reads)
    assert [(a["key"], a["alt_key"], a["agree"]) for a in out] == [("a", "180", 2)]
