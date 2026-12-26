"""v4 XP1：經驗值與等級（docs/v4/E13 §4）。"""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_standards import DAY1, summ

from coach import i18n, progress
from coach.app.engine_service import EngineService
from coach.catalog import load_catalog
from coach.core.config import load_config
from coach.engine import xp
from coach.progress import Progress, XpLog
from coach.web.app import create_app
from coach.web.plan_runner import Run

CFG = load_config()
RULES = CFG.xp


def gain(valid, standard, card="pu_std", unit="reps", done=0):
    return xp.set_xp(card, unit, valid, standard, done, RULES)["xp"]


# ─────────────── 公式 ───────────────
@pytest.mark.parametrize("standard,valid,want", [(10, 10, 10), (10, 30, 40), (20, 30, 35)])
def test_the_three_examples(standard, valid, want):
    assert gain(valid, standard) == want


def test_details_add_up_and_beyond_three_times_the_standard_counts_once():
    x = xp.set_xp("pu_std", "reps", 30, 10, 0, RULES)
    assert (x["base"], x["over"], x["daily_lost"], x["over_units"]) == (10, 30, 0, 20)
    assert gain(40, 10) == 10 + 30 + 10


def test_every_card_has_points_and_any_valid_rep_gives_at_least_one():
    cards = load_catalog()
    assert set(RULES.per_unit) == set(cards) and all(v > 0 for v in RULES.per_unit.values())
    for c, spec in cards.items():
        assert gain(1, 10, c, "seconds" if spec.exercise == "plank" else "reps") >= 1
        assert gain(0, 10, c) == 0


def test_daily_limit_of_one_family():
    assert gain(10, 10, done=50) == 10 and gain(10, 10, done=60) == 5 and gain(10, 10, done=55) == 8   # 5 + 2.5
    assert gain(10, 10, done=120) == 0 and gain(60, 60, "pl_std", "seconds", done=0) == 12
    assert xp.set_xp("pu_std", "reps", 10, 10, 60, RULES)["daily_lost"] == 5


def test_boss_and_plan_bonus():
    assert xp.boss_xp([1, 2, 3], 5, RULES) == 12 and xp.boss_xp([1, 2], 0, RULES) == 0
    assert xp.plan_bonus(8, RULES) == 2 and xp.plan_bonus(0, RULES) == 0


@pytest.mark.parametrize("total,level", [(0, 1), (49, 1), (50, 2), (124, 2), (125, 3), (225, 4), (350, 5), (500, 6), (675, 7), (875, 8), (1100, 9), (1350, 10)])
def test_level_table(total, level):
    assert xp.level(total, RULES)["level"] == level


def test_level_bar():
    assert xp.level(143, RULES) == {"level": 3, "total": 143, "start": 125, "next": 225, "part": .18}


# ─────────────── 紀錄 ───────────────
@pytest.fixture
def lg(tmp_path):
    return XpLog(tmp_path, "s00", RULES)


def res(valid=10, standard=10, unit="reps"):
    return {"valid": valid, "standard": standard, "unit": unit}


def test_same_recording_never_counts_twice_even_after_a_restart(lg, tmp_path):
    a = lg.add_set("s1", "pu_std", "pushup", res(), now=DAY1)
    assert lg.add_set("s1", "pu_std", "pushup", res(99), now=DAY1) == a and lg.total == 10
    again = XpLog(tmp_path, "s00", RULES)
    assert again.add_set("s1", "pu_std", "pushup", res()) == a and again.total == 10
    assert len(lg.path.read_text("utf-8").splitlines()) == 1 and XpLog(tmp_path, "s01", RULES).total == 0


def test_day_total_is_per_family_and_per_day(lg):
    lg.add_set("a", "pu_std", "pushup", res(60, 60), now=DAY1)
    assert lg.add_set("b", "pu_knee", "pushup", res(10, 10), now=DAY1)["xp"] == 4       # 0.8 × 10 × 一半
    assert lg.add_set("c", "sq_std", "squat", res(10, 10), now=DAY1)["xp"] == 6
    assert lg.add_set("d", "pu_std", "pushup", res(10, 10), now=DAY1 + timedelta(days=1))["xp"] == 10


def test_sets_that_do_not_count_give_nothing(lg, tmp_path):
    p = Progress(tmp_path, "s00", CFG.progress)
    for extra in ({"source": "synthetic"}, {"source": "replay"}, {"interrupted": True}, {"setup_skipped": True}):
        assert lg.add_set("s1", "pu_std", "pushup", p.record("pu_std", "reps", summ(9, **extra), 5)) is None
    assert lg.total == 0 and not lg.path.exists()


def test_a_small_target_does_not_make_easy_points(lg, tmp_path):
    """XP 用標準值算；課表的目標在開始時就換成標準值，所以把目標設成 1 下沒有用（見 test_standards 的課表測試）。"""
    p = Progress(tmp_path, "s00", CFG.progress)
    p.ensure("pu_std", "reps", 20)
    assert lg.add_set("s1", "pu_std", "pushup", p.record("pu_std", "reps", summ(20), 1))["xp"] == 20


def test_boss_points_and_level_up(lg):
    r = lg.add_set("s1", "pu_std", "pushup", res(42, 42), {"defeated": [1, 3], "hits": 9}, DAY1)
    assert r["xp"] == 50 and r["boss"] == 8 and (r["level_before"], r["level"]) == (1, 2)


def test_plan_bonus_once_and_versus_three_times_a_day(lg):
    for i in range(2):
        lg.add_set(f"s{i}", "pu_std", "pushup", res(), now=DAY1)
    assert lg.add_plan("run", ["s0", "s1", "s1", "gone"], DAY1)["xp"] == 4
    lg.add_plan("run", ["s0", "s1"], DAY1)
    assert lg.total == 24 and lg.add_plan("empty", [], DAY1) is None
    assert [bool(lg.add_versus(f"m{i}", True, DAY1)) for i in range(4)] == [True, True, True, False]
    assert lg.add_versus("lost", False, DAY1) is None and lg.total == 54


def test_half_written_last_line(lg, tmp_path):
    lg.add_set("a", "pu_std", "pushup", res(), now=DAY1)
    with lg.path.open("ab") as f:
        f.write(b'{"kind": "set", "id": "b", "x')
    again = XpLog(tmp_path, "s00", RULES)
    assert again.total == 10
    again.add_set("c", "pu_std", "pushup", res(), now=DAY1)
    assert XpLog(tmp_path, "s00", RULES).total == 20


# ─────────────── 從錄檔重算 ───────────────
def recording(root: Path, name, s, when, player="s00"):
    d = root / name
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"status": "complete", "schema_ver": 1, "recorded_at": when.astimezone().isoformat(),
        "session": {"subject_id": player, "variation": "pu_std"}, "summary": {k: v for k, v in s.items() if k != "reps"} | {"variation": "pu_std"}}), "utf-8")
    (d / "events.jsonl").write_text("".join(json.dumps({"kind": "rep", "rep": r}) + "\n" for r in s["reps"]), "utf-8")


def test_rebuild_gives_the_same_result_and_ignores_old_tests(tmp_path, monkeypatch, capsys):
    root, p, x = tmp_path / "sessions", Progress(tmp_path, "s00", CFG.progress), XpLog(tmp_path, "s00", RULES)
    recording(root, "old_test", summ(50, sid="old_test"), DAY1 - timedelta(days=30))
    recording(root, "other", summ(50, sid="other"), DAY1, player="s01")
    p.ensure("pu_std", "reps", 10)
    for i, n in enumerate((30, 20)):
        s, when = summ(n, target=10 if i == 0 else 20, sid=f"r{i}"), DAY1 + timedelta(days=i)
        recording(root, f"r{i}", s, when)
        x.add_set(f"r{i}", "pu_std", "pushup", p.record("pu_std", "reps", s, 5, when), now=when)
    x.add_plan("run", ["r0"], DAY1)
    x.add_versus("m", True, DAY1)
    before = x.total
    assert progress.rebuild(tmp_path, root, "s00", CFG, dry_run=True)["new_total"] == before == XpLog(tmp_path, "s00", RULES).total
    x.path.write_text(x.path.read_text("utf-8").replace('"xp": 40', '"xp": 4000'), "utf-8")
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    assert progress.main(["rebuild"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sets"] == 2 and out["new_total"] == before and out["standards"] == {"pu_std": 20}
    assert XpLog(tmp_path, "s00", RULES).total == before and len(list(x.dir.glob("xp_before_*"))) == 1
    assert progress.rebuild(tmp_path, root, "s00", CFG, everything=True, dry_run=True)["sets"] == 3


# ─────────────── 網頁 ───────────────
@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=["features.standards=true", "features.xp=true"])
    app = create_app(svc)
    with TestClient(app, base_url="http://127.0.0.1", follow_redirects=False) as c:
        c.svc, c.runner = svc, app.state.runner
        yield c
        svc.stop()
    i18n.set_lang("zh_TW")


@pytest.mark.parametrize("lang,over", [("zh_TW", "超過標準 40 下 × 1 × 1.5"), ("en", "Over your standard: 40 reps × 1 × 1.5")])
def test_pages_show_details_and_refreshing_adds_nothing(web, lang, over):
    i18n.set_lang(lang)
    assert "Lv 1" in web.get("/").text and "0/50" in web.get("/").text
    web.svc.progress.ensure("pu_std", "reps", 20)
    s = summ(60, target=20, sid="set1") | {"variation": "pu_std", "invalid_reasons": {}, "detections": {}, "prescription": None}
    s["progress"] = web.svc.progress.record("pu_std", "reps", s, 5)
    s["xp"] = web.svc.xp.add_set("set1", "pu_std", "pushup", s["progress"])
    web.svc.summaries["set1"] = s
    for _ in range(2):
        page = web.get("/summary/set1").text
        assert "+80 XP" in page and over in page and i18n.t("xp.level_up", n=2) in page and "80/125" in page


def test_finished_workout_page_shows_the_bonus(web):
    now = datetime.now().astimezone().isoformat()
    for i in range(2):
        web.svc.xp.add_set(f"s{i}", "pu_std", "pushup", res())
    web.runner.run = Run(id="r1", plan_id="p", weekday="sunday", source="camera", created=now, item=0, set=1,
                         items=[{"card": "pu_std", "sets": 2, "target": 10, "unit": "reps", "rest_s": 0}],
                         sets=[{"item": 0, "set": i, "card": "pu_std", "end": "target", "sid": f"s{i}", "valid": 10, "started": now, "ended": now} for i in range(2)])
    web.runner._finish("completed")
    page = web.get("/rest").text
    assert "+24 XP" in page and i18n.t("xp.plan", n=4, factor="1.2") in page
    web.runner._finish("completed")
    assert web.svc.xp.total == 24


def test_engine_adds_points_when_the_set_ends(tmp_path, monkeypatch):
    """假裝合成來源是鏡頭，走完整條路：引擎 → 標準值 → XP → 結算摘要。"""
    monkeypatch.setattr(progress, "REAL", ("synthetic",))
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False,
                        cli=["features.standards=true", "features.xp=true", "features.overtime=true", "web.synthetic_seconds=120"])
    svc.start("pu_std", source="synthetic", extra_cli=["session.target_reps=5"])
    s = svc.wait(60)
    assert s["reps_valid"] == 15 and s["xp"]["xp"] == 20 and svc.xp.total == 20 and s["progress"]["change"]["new"] == 10
