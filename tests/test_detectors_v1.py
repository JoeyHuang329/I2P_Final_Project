"""v1 安全偵測器（05 §2.1 的 S1–S5，L-A 合成層）：PU_SAG、SQ_VALGUS。"""

import pytest
from v1_helpers import card_seconds, kinds, run_card

FPS = 30.0


def _pu_sag_events(stand: float, reps: list[int], dur: float = 1.5, deg: float = 15.0):
    return "[" + ",".join(f"[{stand + 2.5 * k + 0.5},{dur},{deg}]" for k in reps) + "]"


def test_s1_pu_sag_three_injections_three_detections(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    stand, secs = card_seconds("pu_std", 8)
    s, ev = run_card("pu_std", [f"source.synthetic.sag_events={_pu_sag_events(stand, [1, 3, 5])}"],
                     secs)
    dets = [e["info"] for e in kinds(ev, "detection")]
    assert [d["code"] for d in dets] == ["PU_SAG"] * 3
    for d in dets:   # 時間窗確認：t_confirm − t_onset ≈ confirm_ms（100 ms，30 fps 量化）
        assert 0.1 - 1e-3 <= d["t_confirm"] - d["t_onset"] <= 0.1 + 1 / FPS + 1e-3   # as_dict 四捨五入到 0.1 ms
    assert s["invalid_reasons"].get("PU_SAG") == 3        # 違規的那一下不計（嚴格計數）


def test_s2_pu_sag_no_injection_no_alarm(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    _, secs = card_seconds("pu_std", 6)
    s, ev = run_card("pu_std", [], secs)
    assert kinds(ev, "detection") == [] and s["reps_valid"] == 6


def test_s5_cooldown_two_sags_within_4s_speak_once(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    stand, secs = card_seconds("pu_std", 4)
    t0 = stand + 2.5 + 0.4
    s, ev = run_card("pu_std", [f"source.synthetic.sag_events=[[{t0},0.5,15],[{t0 + 1.2},0.5,15]]"],
                     secs)
    assert len(kinds(ev, "detection")) == 1


def test_knee_pushup_uses_knee_body_line(tmp_path, monkeypatch):
    """跪姿：脛骨貼地時 body_line_deg ≈ 17°；若沒有改用 肩–髖–膝 就會每一下都誤報。"""
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    stand, secs = card_seconds("pu_knee", 6)
    s, ev = run_card("pu_knee", [], secs)
    assert kinds(ev, "detection") == [] and s["reps_valid"] == 6
    s, ev = run_card("pu_knee", [f"source.synthetic.sag_events={_pu_sag_events(stand, [2])}"], secs)
    assert [e["info"]["code"] for e in kinds(ev, "detection")] == ["PU_SAG"]


def _frontal_squat(extra):
    return ["session.exercise=squat", "session.view=frontal", "source.synthetic.yaw_deg=0",
            "engine.fsm.squat.signal=knee_angle_3d",
            "source.synthetic.rig={stance_width_ratio: 1.1}", *extra]


def test_s3_sq_valgus_detected_in_descent(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    s, ev = run_card(None, _frontal_squat(["source.synthetic.valgus_events=[[4.3,0.9,0.4]]"]), 9.0)
    dets = [e["info"] for e in kinds(ev, "detection")]
    assert [d["code"] for d in dets] == ["SQ_VALGUS"]
    assert dets[0]["value"] == pytest.approx(0.4, abs=0.08)


def test_s3_sq_valgus_phase_gate_ignores_standing(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    s, ev = run_card(None, _frontal_squat(["source.synthetic.valgus_events=[[0.2,1.0,0.4]]"]), 6.0)
    assert kinds(ev, "detection") == []


def test_s4_sq_valgus_silent_from_the_side(tmp_path, monkeypatch):
    """視角合約：側面看不到膝蓋往內 → off（寧可不說）。"""
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    s, ev = run_card(None, ["session.exercise=squat", "session.view=lateral",
                            "source.synthetic.valgus_events=[[2.0,1.0,0.5]]"], 6.0)
    assert kinds(ev, "detection") == []
