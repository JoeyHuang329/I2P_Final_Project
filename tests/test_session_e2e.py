"""W2 驗收的自動化版本（合成來源；真人版本見 docs/runbook_w2.md）。

    深蹲 10 下（含 3 下刻意半程）→ 計數正確、半程被拒
    每次跑都自動產生錄檔，meta.json 內容完整
    錄檔重播 → 完全相同的結果（Replay-first）
"""

import json

import pytest

from coach.app.live import run
from coach.core.config import load_config
from coach.recording.session_io import load_session
from coach.sim.rig import true_rep_count

DEPTHS = [1.0, 1.0, 0.45, 1.0, 1.0, 0.45, 1.0, 1.0, 0.45, 1.0]   # 10 下，第 3/6/9 下半程
PERIOD, STAND = 2.5, 1.5
SECONDS = STAND + PERIOD * len(DEPTHS) + 0.6


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    return tmp_path


def _cfg(*extra):
    return load_config(profile="synthetic", cli=[
        "session.exercise=squat", "session.view=lateral", "session.subject_id=s99",
        f"source.synthetic.seconds={SECONDS}", f"source.synthetic.period_s={PERIOD}",
        f"source.synthetic.stand_s={STAND}",
        "source.synthetic.squat_depths=[" + ",".join(map(str, DEPTHS)) + "]", *extra])


def test_ten_squats_three_half_counted_and_recorded(data_dir, capsys):
    full, total = true_rep_count(SECONDS, PERIOD, STAND, DEPTHS)
    assert (full, total) == (7, 10)

    summ = run(_cfg(), headless=True)
    s = summ.session
    assert s["reps_valid"] == full
    assert s["reps_attempted"] == total
    assert s["invalid_reasons"] == {"HALF_REP": 3}
    assert [r["valid"] for r in s["reps"]] == [d >= 0.8 for d in DEPTHS]
    assert s["setup_passed_at"] is not None and s["setup_passed_at"] < STAND
    assert abs(abs(s["frozen_view"]["phi"]) - 90) < 15

    # ── 錄檔 ──
    d = summ.recording_dir
    assert d is not None
    sess = load_session(d)
    m = sess.meta
    assert m["status"] == "complete"
    for k in ("app_version", "session", "source", "perception_caps", "config_snapshot",
              "summary", "stats", "rir", "spontaneous_decline_last3", "recorded_at"):
        assert k in m, k
    assert m["session"]["subject_id"] == "s99" and m["session"]["exercise"] == "squat"
    assert m["summary"]["reps_valid"] == 7
    assert m["stats"]["frames"] == sess.n == int(SECONDS * 30)
    assert len(sess.rep_events()) == 10
    assert "s99_squat_lateral" in str(d)
    out = capsys.readouterr().out
    assert out.count("[rep ") == 10 and "[setup] passed" in out


def test_replay_reproduces_identical_reps(data_dir):
    summ = run(_cfg(), headless=True)
    live_reps = summ.session["reps"]

    cfg = load_config(profile="replay", cli=[
        f"source.replay.session={summ.recording_dir}", "session.exercise=squat",
        "session.view=lateral"])
    again = run(cfg, headless=True)
    assert again.recording_dir is None                     # replay profile 不再錄
    rep2 = again.session["reps"]
    assert len(rep2) == len(live_reps)
    for a, b in zip(live_reps, rep2, strict=True):
        assert a["valid"] == b["valid"] and a["reasons"] == b["reasons"]
        assert a["rom_min"] == pytest.approx(b["rom_min"], abs=1e-3)
        assert a["t_end"] == pytest.approx(b["t_end"], abs=1e-6)


def test_other_person_in_frame_never_starts_counting(data_dir):
    summ = run(_cfg("source.synthetic.n_persons=2", "recording.enabled=false"), headless=True)
    assert summ.session["reps_attempted"] == 0
    assert summ.session["setup_passed_at"] is None


def test_wrong_view_never_starts_counting(data_dir):
    summ = run(_cfg("session.view=frontal", "recording.enabled=false"), headless=True)
    assert summ.session["reps_attempted"] == 0


def test_setup_disabled_counts_immediately(data_dir):
    summ = run(_cfg("setup.enabled=false", "recording.enabled=false"), headless=True)
    assert summ.session["reps_valid"] == 7


def test_no_exercise_means_no_session_and_no_recording(data_dir):
    cfg = load_config(profile="synthetic", cli=["source.synthetic.seconds=1"])
    summ = run(cfg, headless=True)
    assert summ.session is None and summ.recording_dir is None
    assert not (data_dir / "sessions").exists()


def test_summary_is_json_serialisable(data_dir):
    summ = run(_cfg("recording.enabled=false"), headless=True)
    json.dumps(summ.as_dict(), default=str)


# ───────────── W3：伏地挺身與棒式 ─────────────
def test_pushup_ten_reps_three_half(data_dir):
    depths = [1.0, 1.0, 0.45] * 3 + [1.0]
    seconds = 1.5 + 2.5 * len(depths) + 0.6
    cfg = load_config(profile="synthetic", cli=[
        "session.exercise=pushup", "source.synthetic.motion=pushup",
        f"source.synthetic.seconds={seconds}",
        "source.synthetic.squat_depths=[" + ",".join(map(str, depths)) + "]",
        "recording.enabled=false"])
    s = run(cfg, headless=True).session
    assert (s["reps_valid"], s["reps_attempted"]) == (7, 10)
    assert s["invalid_reasons"] == {"HALF_REP": 3}


def test_pushup_posture_gate_ignores_standing_person(data_dir):
    """站著時手臂是直的（肘角 ≈ 180°）——沒有姿勢閘門的話 FSM 會進 TOP，深蹲會被當成伏地挺身。"""
    cfg = load_config(profile="synthetic", cli=[
        "session.exercise=pushup", "source.synthetic.motion=squat", "source.synthetic.seconds=12",
        "setup.enabled=false", "recording.enabled=false"])
    s = run(cfg, headless=True).session
    assert s["reps_attempted"] == 0


def test_plank_effective_time_and_sag_warning(data_dir):
    cfg = load_config(profile="synthetic", cli=[
        "session.exercise=plank", "source.synthetic.motion=plank", "source.synthetic.seconds=22",
        "source.synthetic.sag_events=[[6,3,15],[14,2,-16]]"])
    summ = run(cfg, headless=True)
    h = summ.session["hold"]
    assert h["n_breaks"] == 2 and h["break_reasons"] == {"SAG": 1, "PIKE": 1}
    assert h["total_s"] == pytest.approx(22 - 1.0 - 0.6 - 1 / 30, abs=0.15)
    assert 12.5 < h["effective_s"] < 15.0
    assert summ.session["detections"] == {"PL_SAG": 1}
    # 錄檔裡有 hold_break 與 detection 事件，重播得到同樣的結果
    sess = load_session(summ.recording_dir)
    kinds = [e["kind"] for e in sess.events]
    assert kinds.count("hold_break") == 2 and kinds.count("detection") == 1
    rcfg = load_config(profile="replay", cli=[f"source.replay.session={summ.recording_dir}",
                                              "session.exercise=plank"])
    again = run(rcfg, headless=True).session["hold"]
    assert again["effective_s"] == pytest.approx(h["effective_s"], abs=1e-6)


def test_plank_standing_up_ends_hold(data_dir):
    cfg = load_config(profile="synthetic", cli=[
        "session.exercise=plank", "source.synthetic.motion=squat", "source.synthetic.seconds=6",
        "setup.enabled=false", "recording.enabled=false"])
    assert run(cfg, headless=True).session["hold"]["total_s"] == 0


@pytest.mark.parametrize("exercise,expected", [("plank", "plank"), ("pushup", "pushup"),
                                               ("squat", "squat"), (None, "squat")])
def test_synthetic_motion_auto_follows_exercise(exercise, expected):
    """`--profile synthetic --exercise plank` 要產生棒式，而不是預設的深蹲（0.3.0 起 motion: auto）。"""
    from coach.core.registry import FRAME_SOURCES
    from coach.plugins import load_all

    load_all()
    cfg = load_config(profile="synthetic")
    assert cfg.source.synthetic.motion == "auto"
    src = FRAME_SOURCES.build(cfg.source, exercise=exercise)
    assert src.meta.name == f"synthetic:{expected}"
