"""RepFSM 單元測試（T2.3）。

計畫書 04 §8.2 的四個測試（正常、半程、頂端抖動、違規）全部保留，另外補上
修正過的行為（SETUP 停留、缺訊號、逾時、二次下沉、違規不外洩……）。

與計畫書範例的差異：所有合成訊號前面都先「站直」0.5 秒（lead-in）。
真實的 FSM 必須先看到站姿才會開始計數（SETUP → TOP），否則一開機在蹲著的人
就會被算一下。計畫書的範例訊號從 165° 直接往下，用正確的 FSM 一定會失敗。
"""

import numpy as np
import pytest

from coach.core.config import FsmCfg
from coach.engine.fsm import Phase, RepFSM

FPS = 30.0


@pytest.fixture
def cfg():
    return FsmCfg(signal="knee_angle", top_enter=165, descend_enter=155, bottom_enter=95,
                  bottom_exit=105, min_dwell_s=0.12, min_ecc_s=0.5, min_con_s=0.3,
                  max_gap_s=0.5, max_rep_s=10)


def lead_in(seconds=0.5, value=172.0):
    return [value] * int(seconds * FPS)


def rep(lo=80.0, hi=172.0, down_s=1.0, hold_s=0.3, up_s=1.0):
    down = np.linspace(hi, lo, int(down_s * FPS)).tolist()
    hold = [lo] * int(hold_s * FPS)
    up = np.linspace(lo, hi, int(up_s * FPS)).tolist()
    return down + hold + up + [hi] * int(0.4 * FPS)


def run(fsm, sig, violations=None, t0=0.0):
    events = []
    for i, s in enumerate(sig):
        v = (violations or {}).get(i, frozenset())
        events += fsm.update(s, t0 + i / FPS, v)
    return events


def reps_of(events):
    return [e.rep for e in events if e.kind == "rep"]


# ───────────── 計畫書的四個測試 ─────────────
def test_normal_rep_counted(cfg):
    fsm = RepFSM(cfg)
    ev = run(fsm, lead_in() + rep())
    rs = reps_of(ev)
    assert len(rs) == 1 and rs[0].valid, rs
    assert fsm.reps_valid == 1
    r = rs[0]
    assert r.rom_min == pytest.approx(80)
    # 生理時間：離心 ≈ 1.0 s、底部停留 ≈ 0.3 s、向心 ≈ 1.0 s（容許取樣誤差）
    assert r.ecc_s == pytest.approx(1.0, abs=0.15)
    assert r.pause_s == pytest.approx(0.3, abs=0.15)
    assert r.con_s == pytest.approx(1.0, abs=0.25)


def test_half_rep_rejected(cfg):
    fsm = RepFSM(cfg)
    ev = run(fsm, lead_in() + rep(lo=120))
    rs = reps_of(ev)
    assert fsm.reps_valid == 0
    assert len(rs) == 1 and rs[0].reasons == ("HALF_REP",)
    assert fsm.phase is Phase.TOP


def test_jitter_at_top_no_false_count(cfg, rng):
    fsm = RepFSM(cfg)
    sig = (165 + rng.normal(0, 3, 300)).tolist()       # 在 top_enter/descend_enter 附近抖
    ev = run(fsm, lead_in() + sig)
    assert reps_of(ev) == []
    assert fsm.reps_attempted == 0


def test_violation_invalidates(cfg):
    fsm = RepFSM(cfg)
    sig = lead_in() + rep()
    k = len(lead_in()) + 40                            # 落在下蹲途中
    ev = run(fsm, sig, violations={k: frozenset({"SQ_VALGUS"})})
    r = reps_of(ev)[0]
    assert not r.valid and "SQ_VALGUS" in r.reasons
    assert r.violations == ("SQ_VALGUS",)
    assert fsm.reps_valid == 0 and fsm.reps_attempted == 1


# ───────────── 補充：修正過的行為 ─────────────
def test_violation_before_rep_does_not_leak(cfg):
    """計畫書範例的違規集合從不清空；這裡站姿時的違規不能算到下一下頭上。"""
    fsm = RepFSM(cfg)
    ev = run(fsm, lead_in() + rep(), violations={3: frozenset({"SQ_VALGUS"})})
    assert reps_of(ev)[0].valid


def test_violation_does_not_leak_into_next_rep(cfg):
    fsm = RepFSM(cfg)
    first = lead_in() + rep()
    sig = first + rep()
    ev = run(fsm, sig, violations={len(lead_in()) + 40: frozenset({"SQ_VALGUS"})})
    rs = reps_of(ev)
    assert [r.valid for r in rs] == [False, True]


def test_jitter_around_bottom_threshold_single_rep(cfg, rng):
    """底部在 bottom_enter / bottom_exit 之間抖動：遲滯讓它只算一下。"""
    fsm = RepFSM(cfg)
    bottom = (98 + rng.normal(0, 4, 30)).tolist()
    sig = lead_in() + np.linspace(172, 90, 30).tolist() + bottom \
        + np.linspace(98, 172, 30).tolist() + [172] * 12
    ev = run(fsm, sig)
    assert fsm.reps_attempted == 1
    assert reps_of(ev)[0].valid


def test_double_dip_is_one_rep(cfg):
    """起身到一半又蹲回去（ASCEND → BOTTOM）仍是同一下。"""
    fsm = RepFSM(cfg)
    sig = lead_in() + np.linspace(172, 85, 30).tolist() + np.linspace(85, 120, 10).tolist() \
        + np.linspace(120, 85, 10).tolist() + np.linspace(85, 172, 30).tolist() + [172] * 12
    run(fsm, sig)
    assert fsm.reps_attempted == 1


def test_bouncing_flagged(cfg):
    fsm = RepFSM(cfg)
    ev = run(fsm, lead_in() + rep(down_s=0.25, hold_s=0.0, up_s=0.8))
    r = reps_of(ev)[0]
    assert "BOUNCING" in r.reasons and not r.valid


def test_too_fast_concentric_flagged(cfg):
    fsm = RepFSM(cfg)
    ev = run(fsm, lead_in() + rep(down_s=1.0, hold_s=0.0, up_s=0.1))
    assert "TOO_FAST" in reps_of(ev)[0].reasons


def test_setup_requires_dwell(cfg):
    """單一幀的高值不能讓 FSM 離開 SETUP。"""
    fsm = RepFSM(cfg)
    run(fsm, [120.0, 170.0, 120.0, 120.0])
    assert fsm.phase is Phase.SETUP
    run(fsm, lead_in(), t0=1.0)
    assert fsm.phase is Phase.TOP


def test_starting_while_squatting_not_counted(cfg):
    """一開始就蹲著（例如使用者正在調整）→ 站起來那一下不算。"""
    fsm = RepFSM(cfg)
    sig = [85.0] * 30 + np.linspace(85, 172, 30).tolist() + [172] * 15
    run(fsm, sig)
    assert fsm.reps_attempted == 0 and fsm.phase is Phase.TOP


def test_short_gap_tolerated(cfg):
    fsm = RepFSM(cfg)
    sig = lead_in() + rep()
    k = len(lead_in()) + 35
    sig = sig[:k] + [None] * 6 + sig[k + 6:]           # 0.2 s 缺訊號
    ev = run(fsm, sig)
    assert reps_of(ev)[0].valid


def test_long_gap_lost_tracking(cfg):
    fsm = RepFSM(cfg)
    sig = lead_in() + rep()
    k = len(lead_in()) + 35
    sig = sig[:k] + [None] * 30 + sig[k + 30:]          # 1.0 s 缺訊號
    ev = run(fsm, sig)
    rs = reps_of(ev)
    assert rs[0].reasons == ("LOST_TRACKING",)
    assert fsm.reps_valid == 0


def test_nan_is_treated_as_missing(cfg):
    fsm = RepFSM(cfg)
    run(fsm, lead_in() + [float("nan")] * 3 + lead_in())
    assert fsm.phase is Phase.TOP and fsm.reps_attempted == 0


def test_timeout(cfg):
    fsm = RepFSM(cfg)
    sig = lead_in() + np.linspace(172, 85, 30).tolist() + [85.0] * int(11 * FPS)
    ev = run(fsm, sig)
    assert reps_of(ev)[0].reasons == ("TIMEOUT",)
    assert fsm.phase is Phase.SETUP


def test_ten_reps_with_three_half(cfg):
    """W2 驗收的單元版本：10 下含 3 下半程 → 7 有效。"""
    fsm = RepFSM(cfg)
    depths = [80, 80, 125, 80, 80, 125, 80, 80, 125, 80]
    sig = lead_in()
    for lo in depths:
        sig += rep(lo=lo)
    ev = run(fsm, sig)
    rs = reps_of(ev)
    assert fsm.reps_attempted == 10 and fsm.reps_valid == 7
    assert [r.index for r in rs] == list(range(1, 11))
    assert sum(r.reasons == ("HALF_REP",) for r in rs) == 3


def test_events_are_serialisable(cfg):
    import json

    fsm = RepFSM(cfg)
    ev = run(fsm, lead_in() + rep())
    json.dumps([e.as_dict() for e in ev])
    kinds = [(e.phase_from, e.phase_to) for e in ev if e.kind == "phase"]
    assert kinds[:4] == [("SETUP", "TOP"), ("TOP", "DESCEND"), ("DESCEND", "BOTTOM"),
                         ("BOTTOM", "ASCEND")]


def test_reset(cfg):
    fsm = RepFSM(cfg)
    run(fsm, lead_in() + rep())
    fsm.reset()
    assert fsm.phase is Phase.SETUP and fsm.reps_valid == 0 and fsm.last_rep is None


def test_fsm_cfg_threshold_order_validated():
    with pytest.raises(ValueError):
        FsmCfg(signal="knee_angle", top_enter=150, descend_enter=155, bottom_enter=95,
               bottom_exit=105)
    with pytest.raises(ValueError):
        FsmCfg(signal="knee_angle", top_enter=165, descend_enter=155, bottom_enter=110,
               bottom_exit=105)


# ───────────── 突變測試找到的缺口（docs/report/07 §5.2）─────────────
@pytest.mark.parametrize("lowest,valid", [(94.0, True), (96.0, False), (100.0, False)])
def test_depth_just_around_the_limit(cfg, lowest, valid):
    """只測 80 和 120 度的話，門檻鬆 8 度也不會被發現。"""
    fsm = RepFSM(cfg)
    r = reps_of(run(fsm, lead_in() + rep(lo=lowest)))[0]
    assert r.valid is valid and r.reasons == (() if valid else ("HALF_REP",))


@pytest.mark.parametrize("first,seconds", [(False, (1.0, 0.5)), (True, (0.5, 1.0))])
def test_effort_first_exercises_swap_the_two_times(cfg, first, seconds):
    """開合跳、抬腿先用力再放鬆：離開起點的那一段是向心。"""
    fsm = RepFSM(cfg, concentric_first=first)
    r = reps_of(run(fsm, lead_in() + rep(down_s=1.0, hold_s=0.0, up_s=0.5)))[0]
    assert (r.ecc_s, r.con_s) == pytest.approx(seconds, abs=0.12)
