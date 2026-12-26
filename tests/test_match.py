"""v4 RM1／RM2：比分、時間、平手、結束條件（docs/v4/E14 §3），全部用假事件。"""

import pytest

from coach.app.battle import Battle
from coach.app.match import Match, Rules, Score


def rules(**kw):
    return Rules(**(dict(turn_s=60, time_s=60, grace_s=1.5, idle_s=10, bad_reps=3, warnings=3, limits={"squat": 100, "plank": 180},
                         hp_base=40, hp_per_level=20, hp_factor=.8) | kw))


def match(mode="pvp_time", who="ab", level=2, seconds=False, cards=None, weights=None, **kw):
    cards, weights = cards or {}, weights or {}
    return Match.new(mode, rules(**kw), {p: Score(card=cards.get(p, "sq_std"), family="plank" if seconds else "squat", seconds=seconds,
                                                  weight=weights.get(p, 1.0)) for p in who}, level)


def reps(m, p, results, start=100.0, every=2.0, go=True):
    """每 2 秒一下，開始於 start；results 例如 "vvxv"。"""
    if go:
        m.go(p, start)
    for n, r in enumerate(results):
        m.rep(p, r == "v", start + n * every, start + n * every + 1.5)


# ─────────────── 限時賽 ───────────────
def test_time_trial_most_valid_reps_wins():
    m = match()
    reps(m, "a", "vvvxv")
    reps(m, "b", "vvvv", start=500)                                    # 輪流：每個人有自己的開始時刻
    assert m.scores["a"].valid == 4 and m.scores["a"].attempted == 5
    reps(m, "b", "v", start=520, go=False)
    assert m.winners() == ["b"] and m.ranking() == [(1, "b"), (2, "a")]


def test_reps_before_the_start_and_after_the_time_do_not_count():
    m = match()
    m.rep("a", True, 99.0, 100.5)                                      # 還沒開始
    m.go("a", 100)
    m.rep("a", True, 99.9, 101.0)                                      # 開始前就蹲下去了
    m.rep("a", True, 100.0, 101.5)
    m.rep("a", True, 159.0, 161.4)                                     # 時間內開始、1.5 秒內完成
    assert m.scores["a"].valid == 2
    m.rep("a", True, 159.5, 161.6)                                     # 太晚完成
    m.rep("a", True, 160.1, 161.0)                                     # 時間到之後才開始
    assert m.scores["a"].valid == m.scores["a"].attempted == 2


def test_time_is_up_but_the_running_rep_may_finish():
    m = match()
    m.go("a", 100)
    assert m.tick("a", 159.9) is None and m.left_s("a", 159.0) == 1.0 and m.left_s("b", 5) == 60
    assert m.tick("a", 160.0, busy=True) is None and m.tick("a", 161.4, busy=True) is None
    assert m.tick("a", 161.5, busy=True) == "time" and m.tick("a", 162) == "time"
    m.go("b", 100)
    assert m.tick("b", 160.0) == "time" and m.over
    m.rep("b", True, 150, 151)
    assert m.scores["b"].valid == 0                                    # 結束之後不再加分


def test_ties_quality_then_speed_then_a_real_tie():
    m = match()
    reps(m, "a", "vvxv")
    reps(m, "b", "vvv")
    assert m.winners() == ["b"]                                        # 有效率高
    m = match()
    reps(m, "a", "vvv", every=3)
    reps(m, "b", "vvv", every=2)
    assert m.winners() == ["b"]                                        # 比較早做到
    m = match(who="abc")
    for p in "abc":
        reps(m, p, "vvv" if p != "c" else "v")
    assert m.winners() == ["a", "b"] and m.ranking() == [(1, "a"), (1, "b"), (3, "c")]
    assert match().winners() == []                                     # 都沒做就沒有贏家


def test_someone_leaves():
    m = match(who="abc")
    reps(m, "a", "vvvvvv")
    m.finish("a", "left")
    reps(m, "b", "v")
    m.finish("b", "stopped")
    m.finish("c", "stopped")
    assert m.over and m.winners() == ["b"] and m.ranking()[-1] == (3, "a") and m.scores["a"].valid == 6


# ─────────────── 耐久賽 ───────────────
def test_endurance_ends():
    def fresh():
        m = match("pvp_endurance")
        m.go("a", 0)
        return m
    m = fresh()
    reps(m, "a", "v" * 100, start=0, go=False)
    assert m.tick("a", 200) == "limit" and m.left_s("a", 5) is None
    m = fresh()
    reps(m, "a", "vxx", start=0, go=False)
    assert m.tick("a", 5.5) is None
    reps(m, "a", "x", start=6, go=False)
    assert m.tick("a", 7.5) == "bad_reps"
    m = fresh()
    assert m.tick("a", 9.9) is None and m.tick("a", 10) == "idle"       # 10 秒內要有第一下
    m = fresh()
    reps(m, "a", "vxv", start=0, go=False)                              # 最後一次有效在 5.5 秒
    assert m.tick("a", 15.4) is None and m.tick("a", 15.5) == "idle"
    m = fresh()
    assert m.tick("a", 1, warnings=5) is None                           # 開始前的警示不算
    assert m.tick("a", 2, warnings=7) is None and m.tick("a", 3, warnings=8) == "warnings"


def test_invalid_reps_do_not_keep_endurance_alive():
    m = match("pvp_endurance", bad_reps=99)
    reps(m, "a", "xxxxxx", start=0)
    assert m.tick("a", 10) == "idle"


# ─────────────── 合作打 Boss ───────────────
def test_boss_blood_is_shared_and_combos_are_not():
    m = match("pve", level=2)
    assert m.boss.max_hp == round(80 * 2 * .8) == 128
    reps(m, "a", "vvv")                                                 # 10+12+14
    reps(m, "b", "vxv")                                                 # 10+0+10
    assert m.boss.hp == 128 - 36 - 20 and m.scores["a"].best == 3 and m.scores["b"].combo == 1
    assert m.winners() == [] and m.mvp() == "a"


def test_boss_after_boss_and_leaving_keeps_the_damage():
    m = match("pve", who="ab", level=4)
    reps(m, "a", "v" * 12, every=1)                                     # 192 − 200：打倒 Lv 4，溢出不帶走
    assert m.boss.defeated == [4] and m.boss.level == 5 and m.boss.max_hp == round(140 * 1.6) and m.scores["a"].best == 12
    hp = m.boss.hp
    m.finish("a", "left")
    assert m.boss.hp == hp and m.boss.max_hp == round(140 * 1.6) and m.winners() == ["b"] and m.mvp() == "a"
    reps(m, "b", "v" * 24, every=1)
    assert m.boss.defeated == [4, 5] and m.boss.level == 5
    assert sum(s.damage for s in m.scores.values()) == 192 + 224 + (m.boss.max_hp - m.boss.hp)


def test_damage_is_the_same_as_the_single_player_battle():
    b, m = Battle(1), match("pve", who="a", level=1, hp_factor=1.0)
    for v in "vvvxvvvvvvvvvvvvvvvv":
        b.strike(v == "v")
        reps(m, "a", v, go=m.scores["a"].t0 is None)
    assert (m.boss.hp, m.boss.level, m.boss.defeated, m.scores["a"].damage) == (b.hp, b.level, b.defeated, b.total_damage)


# ─────────────── 棒式與讓分 ───────────────
def test_plank_counts_effective_seconds_after_the_start():
    m = match("pvp_time", seconds=True)
    m.go("a", 10)
    m.hold("a", 4.0, 5.0, 9.0)                                          # 開始前撐的不算
    m.hold("a", 5.0, 6.0, 10.0)
    m.hold("a", 12.9, 14.0, 18.0)
    assert m.scores["a"].valid == 7 and m.scores["a"].attempted == 8 and m.scores["a"].hits == 2
    m.hold_break("a", 18.5)
    assert m.scores["a"].combo == 0 and m.scores["a"].streak == 1
    m.hold("a", 90.0, 95.0, 70.1)                                       # 時間到了
    assert m.scores["a"].valid == 7 and m.tick("a", 70.1, busy=True) == "time"


def test_different_cards_need_the_handicap():
    cards, w = {"a": "sq_chair", "b": "sq_std"}, {"a": .5 / .6}
    with pytest.raises(ValueError, match="same card"):
        match(cards=cards)
    m = match(cards=cards, weights=w, handicap=True)
    reps(m, "a", "v" * 6)
    reps(m, "b", "v" * 5)
    assert m.scores["a"].points == 5.0 and m.scores["a"].valid == 6 and m.winners() == ["b"]      # 同分，b 比較早做到
    match("pve", cards=cards)                                            # 合作沒有這個限制
    assert match(weights=w).scores["a"].weight == 1.0                    # 沒開讓分就一定是 1
    with pytest.raises(ValueError, match="players"):
        match(who="a")


def test_state_survives_a_round_trip():
    m = match("pve")
    reps(m, "a", "vvx")
    assert Match.model_validate_json(m.model_dump_json()) == m
