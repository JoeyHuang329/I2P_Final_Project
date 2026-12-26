"""HoldFSM（T3.2）：棒式有效張力時間。"""

import dataclasses
from pathlib import Path

import numpy as np
import pytest

from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.core.config import HoldCfg, load_config
from coach.engine.hold import HoldFSM, HoldPhase
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.perception.tier1.remote_backend import RemotePoseBackend
from coach.recording.session_io import load_session
from coach.source.base import RawFrame

FPS = 30.0


@pytest.fixture
def cfg():
    return HoldCfg(signal="body_line_deg", band=(-10, 8), enter_s=0.6, break_confirm_s=0.4,
                   resume_confirm_s=0.6, max_gap_s=0.5)


def run(fsm, sig, t0=0.0, in_pos=None):
    ev = []
    for i, s in enumerate(sig):
        p = True if in_pos is None else in_pos[i]
        ev += fsm.update(s, t0 + i / FPS, p)
    return ev


def secs(x, v=0.0):
    return [v] * int(round(x * FPS))


def test_clean_hold(cfg):
    fsm = HoldFSM(cfg)
    run(fsm, secs(10.6))
    s = fsm.summary()
    assert fsm.phase is HoldPhase.HOLD
    assert s.total_s == pytest.approx(10.0, abs=0.1)        # 前 0.6 s 是進入確認
    assert s.effective_s == pytest.approx(s.total_s, abs=1e-6)
    assert s.breaks == []


def test_sag_episode_counts_as_one_break_and_is_excluded(cfg):
    fsm = HoldFSM(cfg)
    sig = secs(5.6) + secs(2.0, 15.0) + secs(3.0)
    ev = run(fsm, sig)
    s = fsm.summary()
    assert [b["reason"] for b in s.breaks] == ["SAG"]
    assert s.breaks[0]["peak"] == pytest.approx(15.0)
    # 有效 ≈ 5.0（塌腰前）+ 3.0 − 0.6（恢復確認）
    assert s.effective_s == pytest.approx(7.4, abs=0.15)
    assert s.total_s == pytest.approx(10.0, abs=0.1)
    kinds = [e.kind for e in ev]
    assert kinds.count("hold_break") == 1


def test_pike_reason(cfg):
    fsm = HoldFSM(cfg)
    run(fsm, secs(2.0) + secs(1.0, -18.0))
    assert fsm.summary().breaks[0]["reason"] == "PIKE"


def test_short_excursion_is_not_a_break_but_not_effective(cfg):
    fsm = HoldFSM(cfg)
    run(fsm, secs(3.6) + secs(0.2, 12.0) + secs(2.0))
    s = fsm.summary()
    assert s.breaks == []
    assert s.total_s - s.effective_s == pytest.approx(0.2, abs=0.05)


def test_jitter_around_threshold_does_not_flap(cfg, rng):
    """閾值附近抖動：不對稱遲滯讓中斷次數受控，計時器不會瘋狂啟停。"""
    fsm = HoldFSM(cfg)
    sig = secs(1.0) + (8.0 + rng.normal(0, 1.5, int(10 * FPS))).tolist()
    ev = run(fsm, sig)
    flips = sum(1 for e in ev if e.kind == "phase")
    assert flips <= 6


def test_standing_person_never_starts(cfg):
    """站著時身體線也是直的——姿勢閘門（in_position=False）擋掉。"""
    fsm = HoldFSM(cfg)
    n = int(5 * FPS)
    run(fsm, [0.0] * n, in_pos=[False] * n)
    assert fsm.phase is HoldPhase.SETUP and fsm.summary().total_s == 0


def test_getting_up_pauses_the_hold(cfg):
    fsm = HoldFSM(cfg)
    a, b = int(5.6 * FPS), int(3 * FPS)
    run(fsm, [0.0] * (a + b), in_pos=[True] * a + [False] * b)
    s = fsm.summary()
    assert fsm.phase is HoldPhase.SETUP
    assert s.total_s == pytest.approx(5.0, abs=0.1)
    assert [x["reason"] for x in s.breaks] == ["OUT_OF_POSITION"]


def test_lost_tracking(cfg):
    fsm = HoldFSM(cfg)
    run(fsm, secs(2.0) + [None] * int(1.0 * FPS) + secs(2.0))
    s = fsm.summary()
    assert s.breaks[0]["reason"] == "LOST_TRACKING"
    assert fsm.phase is HoldPhase.HOLD                  # 回來後恢復


def test_nan_is_missing(cfg):
    fsm = HoldFSM(cfg)
    run(fsm, secs(1.0) + [float("nan")] * 3 + secs(1.0))
    assert fsm.phase is HoldPhase.HOLD and fsm.summary().breaks == []


def test_summary_serialisable(cfg):
    import json

    fsm = HoldFSM(cfg)
    run(fsm, secs(3.0) + secs(1.0, 14.0) + secs(1.0))
    fsm.finish(5.0)
    d = fsm.summary().as_dict()
    json.dumps(d)
    assert d["n_breaks"] == 1 and 0 < d["effective_ratio"] < 1


def test_hold_cfg_band_validated():
    with pytest.raises(ValueError):
        HoldCfg(band=(8, -10))


def test_sixty_second_plank_display_numbers(cfg):
    """驗收畫面「總 60 s／有效 47 s」的合成版本：60 s 內兩次 5 s 塌腰、一次 3 s 翹臀。"""
    fsm = HoldFSM(cfg)
    sig = secs(0.6) + secs(15) + secs(5, 15) + secs(15) + secs(5, 14) + secs(10) + secs(3, -16) + secs(7)
    run(fsm, sig)
    s = fsm.summary()
    assert s.total_s == pytest.approx(60.0, abs=0.2)
    assert len(s.breaks) == 3
    assert 43 < s.effective_s < 47
    assert np.isclose(s.effective_ratio, s.effective_s / s.total_s)


def test_lying_on_the_floor_is_not_a_plank():
    """12/26 實測：躺著時身體也是一直線，所以以前會計時。"""
    root = Path(__file__).parent / "data" / "golden" / "syn_plank_lateral_2breaks"
    poses = list(load_session(root).pose_frames())

    def change(n, p, lying, hide):
        kp, vis = p.kp2d.copy(), p.vis.copy()
        for side in ("left", "right"):
            if lying:                                               # 手臂平放在地上：手肘、手腕和肩膀一樣高
                kp[[getattr(J, f"elbow_{side}"), getattr(J, f"wrist_{side}")], 1] = kp[getattr(J, f"shoulder_{side}"), 1]
            if hide and n % 90 > 60:
                vis[getattr(J, f"elbow_{side}")] = 0
        return dataclasses.replace(p, kp2d=kp, vis=vis)

    def run(lying=False, hide=False):
        cfg = load_config(profile="replay", cli=["session.variation=pl_std", "session.exercise=plank", "setup.enabled=false"])
        pipe, session, why = Tier1Pipeline(cfg, RemotePoseBackend()), SetSession(cfg), set()
        for n, p in enumerate(poses):
            tick = session.step(pipe.step(RawFrame(p.ts, None, n, pose=change(n, p, lying, hide))), None)
            why.add(tick.why.code if tick.why else None)
        return session.summary().hold, why

    good, _ = run(lying=False)
    flat, why = run(lying=True)
    assert good["effective_s"] > 5 and flat["total_s"] == 0 and "NOT_LIFTED" in why
    blink, _ = run(lying=False, hide=True)                          # 手肘有時被擋住：不受影響
    assert blink["effective_s"] == pytest.approx(good["effective_s"], abs=.2)


def test_wobbling_over_the_limit_does_not_earn_time(cfg):
    """突變測試找到的缺口（docs/report/07 §5.2）：在 8 度上下來回時，剛回到範圍內的那一幀不算。"""
    fsm = HoldFSM(cfg)
    run(fsm, secs(1.0) + [7.0, 9.0] * 150)                   # 之後 10 秒：每一幀都在換邊
    before = fsm.summary()
    assert before.breaks == []
    assert before.effective_s == pytest.approx(0.4, abs=0.1)
