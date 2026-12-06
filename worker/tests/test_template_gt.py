from ocr_worker.api import _template_gt_items, _template_gt_status


def _t(fields):
    return {"id": 4, "name": "sample_04 の帳票", "fields": fields}


def _f(fid, ok, value, fix=None, type_="amount"):
    last = {"value": value, "model": "qwen3-vl-8b", "ok": ok}
    if fix is not None:
        last["fix"] = fix
    return {"id": fid, "name": fid, "type": type_, "source": "handwritten", "bbox": [0, 0, 1, 1], "last": last}


def test_items_take_ok_reads_and_typed_fixes_only():
    t = _t([_f("f1", True, "R5年度"), _f("f2", False, "1200000", fix="2000000"), _f("f3", False, "x"), _f("f4", None, "y")])
    items = _template_gt_items(t)
    assert [(it["id"], it["value"]) for it in items] == [("tpl4-f1", "R5年度"), ("tpl4-f2", "2000000")]


def test_status_not_taken_synced_and_stale():
    t = _t([_f("f1", True, "R5年度"), _f("f2", False, "1200000", fix="2000000")])
    assert _template_gt_status(t, []) == {"ready": 2, "in_gt": 0, "synced": False}
    gt = _template_gt_items(t) + [{"id": "n1", "value": "typed by hand"}]
    assert _template_gt_status(t, gt) == {"ready": 2, "in_gt": 2, "synced": True}
    t["fields"][1]["last"]["fix"] = "2000001"  # judged again after taking in
    assert _template_gt_status(t, gt)["synced"] is False


def test_sync_replaces_only_this_templates_items(tmp_path):
    import json

    from ocr_worker import store
    from ocr_worker.api import _sync_template_gt

    con = store.connect(tmp_path / "t.db")
    hand = {"id": "n1", "type": "amount", "field": "手入力", "value": "500", "source": "printed"}
    stale = {"id": "tpl4-old", "type": "amount", "field": "消した欄", "value": "1", "source": "printed"}
    con.execute("PRAGMA foreign_keys=OFF")
    con.execute("INSERT INTO numeric_gt_human(page_id, items_json, done, updated_at) VALUES(?,?,?,?)",
                (7, json.dumps([hand, stale]), 1, 0))
    t = {"id": 4, "name": "x", "ref_page_id": 7, "fields": [_f("f1", True, "R5年度"), _f("f2", None, "y")]}
    with store.tx(con):
        r = _sync_template_gt(con, t)
    assert r == {"page_id": 7, "added": 1, "replaced": 1, "kept": 1, "not_ok": 1}
    row = con.execute("SELECT items_json, done FROM numeric_gt_human WHERE page_id=7").fetchone()
    assert [it["id"] for it in json.loads(row["items_json"])] == ["n1", "tpl4-f1"]
    assert row["done"] == 1
