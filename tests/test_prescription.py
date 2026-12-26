"""處方迴圈（05 §2.4 的 P2–P5，L-A 合成層）＋ 每張伏地挺身／深蹲卡的合成端到端（C2）。"""

import pytest
from v1_helpers import card_seconds, cue_ids, kinds, run_card

PUSHUP_SQUAT = ["pu_wall", "pu_incline", "pu_knee", "pu_std", "pu_narrow",
                "sq_chair", "sq_std", "sq_wide", "sq_split"]


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))


def _half_pattern(vid: str) -> list[float]:
    from coach.catalog import load_catalog
    full = float(load_catalog()[vid].demo.get("depths", [1.0])[0])
    half = 0.45 * full if vid != "sq_split" else 0.35
    return [full, full, half] * 3 + [full]               # 10 下，第 3/6/9 下半程


@pytest.mark.parametrize("vid", PUSHUP_SQUAT)
def test_c2_p2_every_card_counts_7_of_10_and_prescription_ok(vid):
    depths = _half_pattern(vid)
    _, secs = card_seconds(vid, len(depths))
    s, ev = run_card(vid, ["source.synthetic.squat_depths=[" + ",".join(map(str, depths)) + "]"],
                     secs)
    assert (s["reps_valid"], s["reps_attempted"]) == (7, 10), s["invalid_reasons"]
    assert s["invalid_reasons"] == {"HALF_REP": 3}
    ready = s["prescription"]["ready"]
    assert ready["ok"] and not ready["timeout"]                          # P2：照做 → 處方確認通過
    for e in kinds(ev, "knob_check"):
        if e["info"]["phase"] == "setup":
            assert e["info"]["ok"] in (True, None), e
    assert "cue_prescription_ok" in cue_ids(ev)
    rom = s["prescription"]["knobs"]["rom"]
    assert (rom["n"], rom["ok"]) == (10, 7)                              # K3 與 HALF_REP 一致


@pytest.mark.parametrize("vid,rig,cue", [
    ("pu_narrow", "{hand_width_ratio: 1.1}", "cue_hands_narrower"),
    ("pu_incline", "{support: floor, distance_m: 2.2}", "cue_raise_hands_more"),
    ("pu_knee", "{support: floor, distance_m: 2.2}", "cue_knees_down"),
    ("sq_wide", "{stance_width_ratio: 1.0}", "cue_feet_wider"),
    ("sq_std", "{stance_width_ratio: 1.9}", "cue_feet_closer"),
    ("sq_split", "{split_ratio: 0.5}", "cue_split_wider"),
])
def test_p3_p4_wrong_setup_gets_the_right_cue_then_times_out(vid, rig, cue):
    s, ev = run_card(vid, [f"source.synthetic.rig={rig}", "source.synthetic.stand_s=14"], 16.0)
    said = [e["info"]["cue"] for e in kinds(ev, "prescription_cue")]
    assert said and set(said) == {cue}, said                             # 一次只修一件事
    ready = s["prescription"]["ready"]
    assert ready["timeout"] and not ready["ok"]                          # P4：10 s 後照樣開始
    assert "cue_prescription_give_up" in cue_ids(ev)


def test_p5_counting_not_affected_by_wrong_width():
    stand, secs = card_seconds("pu_narrow", 6)
    s, _ = run_card("pu_narrow", ["source.synthetic.rig={hand_width_ratio: 1.1}",
                                  f"source.synthetic.stand_s={stand + 9}"], secs + 9)
    assert s["prescription"]["ready"]["timeout"]
    assert (s["reps_valid"], s["reps_attempted"]) == (6, 6)              # D8：照樣計數
    w = s["prescription"]["knobs"]["width"]
    assert w["n"] >= 6 and w["ok"] == 0                                  # 每一下的頂端漂移檢查都不符


def test_k3_two_shallow_reps_trigger_mismatch_cue():
    depths = [1.0, 0.45, 0.45, 1.0]
    _, secs = card_seconds("sq_std", len(depths))
    s, ev = run_card("sq_std", ["source.synthetic.squat_depths=[1.0,0.45,0.45,1.0]"], secs)
    mm = [e["info"] for e in kinds(ev, "variation_mismatch")]
    assert [(m["knob"], m["cue"], m["rep"]) for m in mm] == [("rom", "cue_sq_shallow", 3)]


def test_k4_slow_switch():
    _, secs = card_seconds("pu_std", 4)
    s, ev = run_card("pu_std", ["session.slow_eccentric=true"], secs)
    t = s["prescription"]["knobs"]["tempo"]
    assert t["n"] == 4 and t["ok"] == 0                                  # 合成動作離心約 1.1 s
    assert "cue_slow_down" in [e["info"]["cue"] for e in kinds(ev, "variation_mismatch")]
    s, _ = run_card("pu_std", [], secs)
    assert "tempo" not in s["prescription"]["knobs"]                     # 關閉時不量 K4


def test_two_stage_squat_turns_and_refreezes_view():
    _, secs = card_seconds("sq_std", 3)
    s, ev = run_card("sq_std", [], secs)
    phases = [(e["from"], e["to"]) for e in kinds(ev, "phase")
              if e["to"] in ("PRESCRIBE", "TURN", "COUNTING")]
    assert phases == [("SETUP_CHECK", "PRESCRIBE"), ("PRESCRIBE", "TURN"), ("TURN", "COUNTING")]
    assert abs(abs(s["frozen_view"]["phi"]) - 90) < 15                   # 計數用側面
    assert "cue_turn_lateral" in cue_ids(ev)
    assert s["reps_valid"] == 3
