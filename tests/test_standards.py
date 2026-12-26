"""v4 PG1：個人標準值（docs/v4/E13 §3）。合成來源不算數，所以這裡用假造的鏡頭結算摘要。"""

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.core.config import ProgressCfg
from coach.engine import standards
from coach.progress import Progress
from coach.web.app import create_app

RULES = ProgressCfg()
DAY1 = datetime(2026, 12, 28, 9, 0)


def summ(good, bad=0, target=None, sid="s1", *, tail=0, lost=0, source="camera", **kw):
    """good 有效、bad 無效（先做）、lost 沒量完、tail 超標階段最後連續的無效。"""
    marks = [("HALF_REP",)] * bad + [("LOST_TRACKING",)] * lost + [()] * good + [("HALF_REP",)] * tail
    reps = [{"index": i, "valid": not r, "reasons": list(r), "rom_min": 90.0, "ecc_s": 1.0} for i, r in enumerate(marks, 1)]
    out = {"source": source, "interrupted": False, "session_id": sid, "exercise": "pushup", "reps": reps,
           "reps_valid": good, "reps_attempted": len(reps), "hold": None}
    if target is not None:
        out["target"] = {"value": target, "unit": "reps", "reached": good >= target,
                         "at_reach": bad + lost + min(good, target), "ended_at": 50.0}
    return out | kw


# ─────────────── §3.2 的四列例子 ───────────────
@pytest.mark.parametrize("ref,good,tried,q,new", [(10, 30, 32, 94, 20), (20, 22, 23, 96, 21), (21, 24, 34, 71, 21), (21, 30, 31, 97, 26)])
def test_the_four_examples(ref, good, tried, q, new):
    valid, quality = standards.result(summ(good, tried - good, ref))
    assert valid == good and round(100 * quality) == q
    assert (standards.raised(ref, valid, quality, "reps", RULES) or ref) == new


def test_limits_when_going_up():
    up = lambda ref, n, unit="reps", **k: standards.raised(ref, n, 1.0, unit, RULES.model_copy(update=k))   # noqa: E731
    assert up(10, 11) == 11 and up(3, 30) == 6                               # 至少 +1，最多兩倍
    assert up(25, 100) == 30 and up(30, 60) is None and up(40, 60) is None   # 單卡上限；本來就超過的不會被調低
    assert up(50, 90, "seconds") == 60 and up(10, 10) is None
    assert up(10, 30, up_fraction=1.0, max_factor=9) == 30


def test_quality_ignores_unmeasured_and_at_most_two_reps_at_the_very_end():
    q = lambda **k: standards.result(summ(**k), RULES.ignore_last)[1]        # noqa: E731
    assert q(good=8, bad=2) == .8 and q(good=8, bad=2, lost=5) == .8
    assert q(good=12, target=10, tail=2) == 1.0
    assert q(good=12, target=10, tail=3) == pytest.approx(12 / 13)
    assert q(good=12, bad=3, target=10, tail=2) == .8                        # 更早的無效下照算
    assert q(good=8, target=10, tail=2) == .8 and q(good=12, tail=2) == pytest.approx(12 / 14)   # 沒有超標階段
    s = summ(12, target=10, tail=2)
    assert standards.result(s, 2)[0] == 12 and s["reps_attempted"] == 14     # 次數與紀錄照舊


def test_plank_quality_ignores_only_the_final_collapse():
    hold = {"total_s": 22.0, "effective_s": 18.0, "breaks": [{"reason": "SAG", "t_start": 3.0, "t_end": 5.0},
                                                             {"reason": "SAG", "t_start": 48.0, "t_end": 50.0}]}
    s = {"hold": hold, "target": {"value": 10, "reached": True, "at_reach": 0, "ended_at": 50.0}}
    assert standards.result(s, 2) == (18, 18 / 20)
    assert standards.result({"hold": hold}, 2) == (18, 18 / 22)
    assert standards.result({"hold": {"total_s": 0, "effective_s": 0, "breaks": []}}) == (0, 0.0)


# ─────────────── 存檔與規則 ───────────────
@pytest.fixture
def pg(tmp_path):
    return Progress(tmp_path, "s00", RULES)


def do(pg, good, day=0, sid=None, card="pu_std", **k):
    pg.n = getattr(pg, "n", 0) + 1
    return pg.record(card, "reps", summ(good, sid=sid or f"s{pg.n}", **k), 5, DAY1 + timedelta(days=day))


def test_first_time_uses_the_menu_dose_and_every_change_is_explained(pg, tmp_path):
    assert pg.ensure("pu_std", "reps", 10) == 10 and pg.ensure("pu_std", "reps", 3) == 10
    r = do(pg, 30, bad=2, target=10)
    assert r["change"] == {"old": 10, "new": 20, "why": "better"} and r["over"] == 20 and pg.standard("pu_std") == 20
    data = json.loads((tmp_path / "players" / "s00" / "progress.json").read_text("utf-8"))
    assert data["cards"]["pu_std"]["history"][0] | {"at": 0} == {"at": 0, "sid": "s1", "old": 10, "new": 20, "why": "better"}
    assert Progress(tmp_path, "s00", RULES).standard("pu_std") == 20
    assert Progress(tmp_path, "s01", RULES).standard("pu_std") is None       # 每位玩家各自一份


def test_every_set_of_one_workout_is_compared_with_the_standard_at_its_start(pg):
    pg.ensure("pu_std", "reps", 10)
    do(pg, 30, target=10)
    assert do(pg, 28, target=10)["change"] is None and pg.standard("pu_std") == 20
    assert do(pg, 8, target=10)["change"] is None                            # 第二組比新標準少，也不算「不到七成」
    assert do(pg, 13, 1, target=20)["change"] is None and do(pg, 13, 2, target=20)["change"]["new"] == 18


def test_same_recording_is_counted_once(pg):
    pg.ensure("pu_std", "reps", 10)
    assert do(pg, 30, target=10, sid="a")["change"] and do(pg, 30, target=20, sid="a")["change"] is None
    assert pg.standard("pu_std") == 20


def test_two_low_training_days_in_a_row_lower_it_by_a_tenth(pg):
    pg.ensure("pu_std", "reps", 20)
    assert do(pg, 13, 0, target=20)["change"] is None
    assert do(pg, 5, 0, target=20)["change"] is None                         # 同一天不算第二天
    assert do(pg, 13, 3, target=20)["change"] == {"old": 20, "new": 18, "why": "low"}   # 中間隔幾天沒關係
    assert do(pg, 5, 3, target=20)["change"] is None and pg.standard("pu_std") == 18
    assert do(pg, 12, 4, target=18)["change"] is None                        # 調過之後重新算兩天
    assert do(pg, 12, 5, target=18)["change"]["new"] == 16


def test_one_good_set_that_day_is_enough(pg):
    pg.ensure("pu_std", "reps", 20)
    do(pg, 5, 0, target=20)
    do(pg, 14, 0, target=20)                                                 # 剛好七成
    assert do(pg, 5, 1, target=20)["change"] is None
    assert do(pg, 5, 2, target=20)["change"]["new"] == 18
    assert do(pg, 15, 2, target=20)["change"] == {"old": 18, "new": 20, "why": "undo_low"}   # 當天後來做到了
    do(pg, 5, 3, target=20)
    do(pg, 20, 4, target=20)
    assert do(pg, 5, 5, target=20)["change"] is None                         # 中間有一天做到就重新算


def test_free_practice_and_boss_only_raise_it(pg):
    assert do(pg, 2, 0)["standard"] == 5                                     # 沒有標準值：菜單給這張卡的劑量
    assert do(pg, 1, 1)["change"] is None and do(pg, 1, 2)["change"] is None and pg.standard("pu_std") == 5
    assert do(pg, 9, 2)["change"] == {"old": 5, "new": 7, "why": "better"}


@pytest.mark.parametrize("extra", [{"source": "synthetic"}, {"source": "replay"}, {"interrupted": True}, {"setup_skipped": True}])
def test_sets_that_do_not_count(pg, extra):
    assert do(pg, 30, target=10, **extra) is None and pg.standard("pu_std") is None


def test_floor_and_nothing_attempted(pg):
    pg.ensure("pu_std", "reps", 3)
    assert do(pg, 1, 0, target=3)["change"] is None and do(pg, 1, 1, target=3)["change"] is None
    pg.ensure("sq_std", "reps", 10)
    for d in range(3):
        assert do(pg, 0, d, target=10, card="sq_std")["change"] is None      # 一下都沒做（沒走進畫面）不算


def test_undo_only_the_last_change_and_only_once(pg):
    pg.ensure("pu_std", "reps", 10)
    do(pg, 30, target=10, sid="a")
    assert not pg.undo("pu_std", "other") and pg.undo("pu_std", "a") and pg.standard("pu_std") == 10
    assert not pg.undo("pu_std", "a") and not pg.undo("sq_std", "a")


def test_broken_file_is_kept_and_training_goes_on(pg, tmp_path):
    pg.ensure("pu_std", "reps", 10)
    pg.path.write_text("{oops", encoding="utf-8")
    again = Progress(tmp_path, "s00", RULES)
    assert again.standard("pu_std") is None and list(pg.dir.glob("progress_unreadable_*.json"))
    with pytest.raises(ValueError):
        Progress(tmp_path, "../x", RULES)


# ─────────────── 網頁與整場 ───────────────
ITEMS = [{"card": "pu_std", "sets": 2, "target": 8, "unit": "reps", "rest_s": 60}]


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=["features.standards=true"])
    app = create_app(svc)
    with TestClient(app, base_url="http://127.0.0.1", follow_redirects=False) as c:
        c.svc, c.runner = svc, app.state.runner
        c.post("/api/plan/activate", headers={"X-Coach-Plan": "1"},
               json={"source": "rules", "days": [{"weekday": "sunday", "items": ITEMS}]})
        yield c
        c.runner.shutdown()
        svc.stop()
    i18n.set_lang("zh_TW")


def test_the_plan_uses_the_standard_and_the_first_dose_becomes_it(web, monkeypatch):
    monkeypatch.setattr(web.runner, "_spawn", lambda: None)
    assert "8" in web.get("/").text and web.svc.progress.standard("pu_std") is None
    web.post("/api/plan/start", data={"weekday": "sunday", "source": "synthetic"})
    assert web.runner.run.items[0].target == 8 and web.svc.progress.standard("pu_std") == 8
    web.svc.progress.record("pu_std", "reps", summ(24, target=8), 5)
    assert web.runner.run.items[0].target == 8                               # 同一場中途不變
    web.runner.run.status = "completed"
    web.post("/api/plan/start", data={"weekday": "sunday", "source": "synthetic"})
    assert web.runner.run.items[0].target == 16
    assert web.svc.default_dose("pu_std", "pushup") == 8 and web.svc.default_dose("sq_std", "squat") == 5


@pytest.mark.parametrize("lang,line,undo", [("zh_TW", "標準：8 → 16 下", "改回原本的標準"), ("en", "8 → 16 reps", "Change it back")])
def test_summary_page_explains_and_can_undo(web, lang, line, undo):
    i18n.set_lang(lang)
    s = summ(24, target=8, sid="set1") | {"variation": "pu_std", "invalid_reasons": {}, "detections": {}, "prescription": None}
    web.svc.progress.ensure("pu_std", "reps", 8)
    s["progress"] = web.svc.progress.record("pu_std", "reps", s, 5)
    web.svc.summaries["set1"] = s
    page = web.get("/summary/set1").text
    assert line in page and undo in page and i18n.t("progress.over.reps", n=16) in page
    r = web.post("/api/progress/undo", data={"card": "pu_std", "sid": "set1"})
    assert r.headers["location"] == "/summary/set1" and web.svc.progress.standard("pu_std") == 8
    page = web.get("/summary/set1").text
    assert "/api/progress/undo" not in page and i18n.t("progress.undone") in page


def test_at_the_cap_a_harder_tested_card_is_suggested(web):
    s = summ(30, target=30, sid="x") | {"variation": "pu_knee", "invalid_reasons": {}, "detections": {}, "prescription": None}
    web.svc.progress.ensure("pu_knee", "reps", 30)
    s["progress"] = web.svc.progress.record("pu_knee", "reps", s, 5)
    web.svc.summaries["x"] = s
    assert 'href="/variation/pu_std"' in web.get("/summary/x").text


def test_engine_writes_the_result_into_the_summary(tmp_path, monkeypatch):
    """合成來源不算數：欄位是 None，也不會留下標準值。"""
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=["features.standards=true"])
    svc.start("pu_std", source="synthetic", extra_cli=["session.target_reps=2"])
    assert svc.wait(60)["progress"] is None and not (tmp_path / "players").exists()
