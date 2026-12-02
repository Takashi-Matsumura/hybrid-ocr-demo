from ocr_worker.pipeline import RunConfig, decide, replay_hybrid

LN = {"text": "数量:1,200個 单価:¥18", "bbox": [0, 0, 100, 20], "confidence": 0.86}
FIX = {"text": "数量: 1,200個 単価: ¥18"}
SAME = {"text": "数量：1,200個 单価：￥18"}  # same after normalization


def cfg(**kw) -> RunConfig:
    c = RunConfig(method=kw.pop("method", "C"), **kw)
    c.validate()
    return c


def test_above_tau_keeps_ocr():
    out = decide(LN, 0.96, 0.95, cfg(), FIX, None)
    assert out["provenance"] == "ocr" and out["text"] == LN["text"] and not out["routed"]


def test_agreement_is_consensus_and_keeps_ocr_text():
    out = decide(LN, 0.86, 0.95, cfg(), SAME, None)
    assert out["provenance"] == "consensus" and out["text"] == LN["text"]


def test_dispute_policies():
    assert decide(LN, 0.86, 0.95, cfg(dispute="prefer_vlm"), FIX, None)["text"] == FIX["text"]
    assert decide(LN, 0.86, 0.95, cfg(dispute="prefer_ocr"), FIX, None)["text"] == LN["text"]
    h = decide(LN, 0.86, 0.95, cfg(dispute="human"), FIX, None)
    assert h["provenance"] == "human" and h["needs_human"] and h["text"] == LN["text"]


def test_vote_majority_with_vlm1():
    c = cfg(method="D", vlm_models=["a", "b"])
    out = decide(LN, 0.86, 0.95, c, FIX, {"text": "数量:1,200個 単価:¥18"})
    assert out["provenance"] == "consensus" and out["text"] == FIX["text"]


def test_vote_majority_with_ocr():
    c = cfg(method="D", vlm_models=["a", "b"])
    out = decide(LN, 0.86, 0.95, c, FIX, SAME)
    assert out["provenance"] == "consensus" and out["text"] == LN["text"]


def test_vote_three_way_goes_to_human():
    c = cfg(method="D", vlm_models=["a", "b"])
    out = decide(LN, 0.86, 0.95, c, FIX, {"text": "全然ちがう"})
    assert out["provenance"] == "human" and out["needs_human"]


def test_guard_rejects_runaway_output():
    long = {"text": LN["text"] + " 品名: ステンレスボルト M8×25 小計: ¥21,600"}
    out = decide(LN, 0.86, 0.95, cfg(dispute="prefer_vlm"), long, None)
    assert out["text"] == LN["text"] and "vlm_rejected" in out["flags"]


def test_none_confidence_routed_only_when_configured():
    assert decide(LN, None, 0.95, cfg(route_none=True), FIX, None)["routed"]
    assert not decide(LN, None, 0.95, cfg(route_none=False), FIX, None)["routed"]


def test_replay_marks_missing_rereads():
    c = cfg(dispute="prefer_vlm")
    lines = [LN, {**LN, "confidence": 0.99}]
    v1 = {"0": FIX}  # line 1 was never re-read
    out = replay_hybrid(c, lines, v1, {}, 1.0)
    assert out[0]["text"] == FIX["text"]
    assert "vlm_missing" in out[1]["flags"]
