"""v4 BX1：達標後可以繼續做（docs/v4/E13 §2）。關閉時與 A2 相同（A2 的測試沒有改）。"""

import pytest

from coach import i18n
from coach.app.engine_service import EngineService
from coach.app.session import CueRequest
from coach.audio.engine import AudioEngine
from coach.core.config import load_config
from coach.engine.set_control import CODE, OvertimeRules, SetController

R = OvertimeRules(idle_s=5, stuck_s=12, bad_reps=2, warnings=3, limit=30)


def play(c, steps):
    """steps：(t, 有效, 嘗試, 正在一下之中, 安全警示)。回傳 [(t, 事件或提示)]。"""
    out = []
    for t, done, tried, busy, warn in steps:
        if c.finished_at is not None:
            break
        ev, cues = c.update(t, done, tried, busy, warn)
        out += [(t, e.kind) for e in ev] + [(t, x) for x in cues]
    return out


def reps(start, results, t0=0.0, period=2.0):
    """一連串完成的下：每下先「進行中」再完成。results：True = 有效。"""
    good, tried, t, out = start[0], start[1], t0, []
    for ok in results:
        out.append((t + .1, good, tried, True, 0))
        good, tried = good + ok, tried + 1
        out.append((t + period - .1, good, tried, False, 0))
        t += period
    return out


def reached(unit="reps", target=10, rules=R):
    c = SetController(target, unit, rules=rules)
    c.update(0.0, target - 1, target - 1)
    assert play(c, [(1.0, target, target, False, 0)])[-1] == (1.0, "cue_target_go_on")
    assert c.phase == "waiting" and c.finished_at is None
    return c


def test_stops_five_seconds_after_the_target_when_nothing_more_happens():
    c = reached()
    assert play(c, [(5.9, 10, 10, False, 0)]) == []
    assert play(c, [(6.0, 10, 10, False, 0)]) == [] and c.finished_at == 6.0 and c.end == "idle"
    assert c.as_dict() | {"ended_at": 6.0} == {"value": 10, "unit": "reps", "left": 0, "reached": True, "phase": "done",
                                              "over": 0, "end": "idle", "at_reach": 10, "ended_at": 6.0}
    assert c.update(99, 20, 20) == ([], [])                                  # 結束之後不再說話


def test_going_on_counts_the_extra_reps_until_the_user_stops():
    c = reached()
    seen = play(c, reps((10, 10), [True] * 7, 3.0))
    assert [k for _, k in seen] == ["overtime_start"] and c.over == 7 and c.phase == "overtime"
    seen = play(c, [(21.8, 17, 17, False, 0), (22.0, 17, 17, False, 0)])
    assert [k for _, k in seen] == ["overtime_end", "cue_overtime_done"] and c.end == "idle"


def test_two_invalid_reps_in_a_row_end_it_but_one_does_not():
    c = reached()
    play(c, reps((10, 10), [True, False, True, False, False, True], 3.0))
    assert c.end == "bad_reps" and c.done == 12


def test_limit_safety_warnings_and_getting_stuck():
    c = reached(rules=OvertimeRules(5, 12, 2, 3, 12))
    play(c, reps((10, 10), [True] * 4, 3.0))
    assert c.end == "limit" and c.over == 2
    c = reached()
    play(c, [(2, 10, 10, True, 1), (3, 10, 10, True, 2)])
    assert c.finished_at is None
    play(c, [(4, 10, 10, True, 3)])
    assert c.end == "warnings"
    c = SetController(10, "reps", rules=R)                                   # 達標之前的警示不算
    c.update(0, 9, 9, False, 5)
    c.update(1, 10, 10, False, 5)
    play(c, [(2, 10, 10, True, 6)])
    assert c.finished_at is None
    play(c, [(13.9, 10, 10, True, 6)])
    assert c.finished_at is None                                             # 一下可以做很久
    play(c, [(14.0, 10, 10, True, 6)])
    assert c.end == "idle"


def test_plank_goes_on_while_the_position_is_held():
    c = reached("seconds", 10, OvertimeRules(2, 12, 2, 3, 30))
    seen = play(c, [(1 + i / 10, 10 + i / 10, 0, True, 0) for i in range(1, 80)])
    assert [k for _, k in seen] == ["overtime_start"] and c.over == 7
    seen = play(c, [(9.0 + i / 10, 17.9, 0, False, 0) for i in range(25)])
    assert c.finished_at == pytest.approx(10.9) and seen[-1][1] == "cue_overtime_done"


def test_long_planks_are_not_mistaken_for_being_stuck():
    c = reached("seconds", 10, OvertimeRules(2, 12, 2, 3, 100))
    play(c, [(1 + i, 10 + i, 0, True, 0) for i in range(1, 60)])
    assert c.finished_at is None


# ─────────────── 引擎 ───────────────
def make(tmp_path, monkeypatch, *cli, flag=True):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    return EngineService(profile="synthetic", realtime=False, audio=False,
                         cli=["web.synthetic_seconds=600", f"features.overtime={str(flag).lower()}", *cli])


def run(svc, card, *extra, lang="zh_TW"):
    q = svc.subscribe()
    svc.start(card, source="synthetic", lang=lang, extra_cli=list(extra))
    s = svc.wait(60)
    svc.unsubscribe(q)
    return s, list(q.queue)


@pytest.mark.parametrize("lang,words", [("zh_TW", "超標 +"), ("en", "Over target +")])
def test_engine_keeps_counting_up_to_three_times_the_target(tmp_path, monkeypatch, lang, words):
    s, ev = run(make(tmp_path, monkeypatch), "pu_std", "session.target_reps=2", lang=lang)
    assert s["reps_valid"] == 6 and s["target"]["over"] == 4 and s["target"]["end"] == "limit"
    texts = [e["target"]["text"] for e in ev if e["type"] == "tick" and e.get("target")]
    assert any(words in x for x in texts) and i18n.t("plan.over.waiting") in texts
    cues = [e["cue_id"] for e in ev if e["type"] == "cue"]
    assert cues.count("cue_target_go_on") == cues.count("cue_overtime_done") == 1 and "cue_target_hit" not in cues
    i18n.set_lang("zh_TW")


def test_safety_cap_of_the_exercise(tmp_path, monkeypatch):
    s, _ = run(make(tmp_path, monkeypatch, "overtime.max_reps.pushup=3"), "pu_std", "session.target_reps=2")
    assert s["reps_valid"] == 3
    s, _ = run(make(tmp_path, monkeypatch), "pl_std", "session.target_hold_s=3")
    assert 9 <= s["hold"]["effective_s"] < 9.5 and s["target"]["end"] == "limit"


def test_flag_off_is_exactly_a2_and_free_practice_never_has_overtime(tmp_path, monkeypatch):
    s, ev = run(make(tmp_path, monkeypatch, flag=False), "pu_std", "session.target_reps=2")
    assert s["reps_valid"] == 2 and s["target"] == {"value": 2, "unit": "reps", "left": 0, "reached": True}
    assert "progress" not in s
    s, _ = run(make(tmp_path, monkeypatch, "web.synthetic_seconds=8"), "pu_std")
    assert "target" not in s


def test_camera_dying_after_the_target_still_ends_the_set(tmp_path, monkeypatch):
    """達標後鏡頭斷線、再也沒有新影格：不可以永遠停在「想做就繼續」。"""
    from coach.catalog import load_catalog, synthetic_overrides
    from coach.source.synthetic import SyntheticSource

    def factory(cfg, attempt):
        if attempt:
            raise ConnectionError("gone")
        syn = cfg.source.model_copy(update={"synthetic": cfg.source.synthetic.model_copy(update={"seconds": 9.0})})
        return SyntheticSource(syn, realtime=False, exercise="pushup",
                               variation=synthetic_overrides(load_catalog()["pu_std"], syn.synthetic))

    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", realtime=False, audio=False, source_factory=factory,
                        cli=["features.overtime=true", "overtime.stuck_s=0.5", "session.finish_max_s=0.5", "web.camera_retry_s=0.1",
                             "recording.enabled=false"])
    svc.start("pu_std", source="camera", extra_cli=["session.target_reps=1", "source.kind=camera"])
    s = svc.wait(30)
    assert not svc.running and s["target"]["reached"]


def test_new_cues_are_bilingual_and_optional(tmp_path):
    a = AudioEngine(load_config(cli=["audio.backend='null'"]).audio, tmp_path).start()       # 還沒合成
    for c in ("cue_target_go_on", "cue_overtime_done"):
        assert all(i18n.cues(x)[c]["text"] and i18n.cues(x)[c]["track"] == "cognitive" for x in i18n.LANGS)
        assert a.request(CueRequest(c, "cognitive", CODE, 0.0, 0.0))["outcome"] == "null"
