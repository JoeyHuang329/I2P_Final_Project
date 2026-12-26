"""v4 A3：整場摘要（docs/v4/E05 §2.3）。"""

import json

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web import plans
from coach.web.app import create_app
from coach.web.plan_runner import Run, SetResult

T0, T1 = "2026-01-01T10:00:00+08:00", "2026-01-01T10:12:20+08:00"


def one(item, n, card, end="target", valid=0, tried=0, hold=None, sid=None, **reasons):
    return SetResult(item=item, set=n, card=card, end=end, valid=valid, attempted=tried, hold_s=hold, sid=sid, reasons=reasons, started=T0, ended=T1)


def make(tmp_path, monkeypatch, *cli, on=True):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    i18n.set_lang("zh_TW")
    app = create_app(EngineService(profile="synthetic", audio=False, cli=[f"features.session_summary={str(on).lower()}", *cli]))
    items = [plans.Item(card="sq_std", sets=2, target=8, unit="reps", rest_s=30), plans.Item(card="pl_std", sets=2, target=20, unit="seconds", rest_s=30),
             plans.Item(card="pu_std", sets=1, target=5, unit="reps", rest_s=0)]
    app.state.runner.run = Run(id="r1", plan_id="p", weekday="monday", source="synthetic", created=T0, ended=T1, status="ended", phase="done", items=items,
                               sets=[one(0, 0, "sq_std", valid=8, tried=10, sid="a", HALF_REP=2), one(0, 1, "sq_std", "interrupted", valid=1, tried=1, TOO_FAST=1),
                                     one(0, 1, "sq_std", valid=11, tried=11, sid="b"), one(1, 0, "pl_std", "stopped", hold=12.4)])
    return app


@pytest.fixture(autouse=True)
def back():
    yield
    i18n.set_lang("zh_TW")


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_summary(tmp_path, monkeypatch, lang):
    app = make(tmp_path, monkeypatch, "features.standards=true", "features.xp=true")
    svc = app.state.service
    progress = {"cards": {"sq_std": {"value": 10, "unit": "reps", "history": [{"at": T1, "sid": "b", "old": 8, "new": 10, "why": "better"}]}}}
    svc.progress.dir.mkdir(parents=True, exist_ok=True)
    svc.progress.path.write_text(json.dumps(progress), "utf-8")
    svc.progress._data = svc.progress._load()
    i18n.set_lang(lang)
    whole = plans.run_summary(svc, app.state.runner.catalog(), app.state.runner.run)
    squat, plank, push = whole["items"]
    assert [s["ok"] for s in squat["sets"]] == [True, True] and "10" in squat["sets"][0]["text"] and "3" in squat["sets"][1]["over"]      # 中斷的那次不算
    assert "×2" in squat["reasons"] and i18n.reason("TOO_FAST", "squat") not in squat["reasons"]
    assert "8" in squat["standard"] and "10" in squat["standard"] and plank["standard"] == ""
    assert "12/20" in plank["sets"][0]["text"] and not plank["sets"][0]["ok"] and "1" in plank["left"]
    assert push["sets"] == [] and "1" in push["left"]
    assert "2" in whole["lines"][0] and "5" in whole["lines"][0] and "12" in whole["lines"][-1]
    page = TestClient(app, base_url="http://127.0.0.1").get("/rest").text
    assert 'id="session"' in page and 'href="/summary/a"' in page and "/review/" not in page and squat["standard"] in page


def test_undone_change_is_not_reported(tmp_path, monkeypatch):
    app = make(tmp_path, monkeypatch, "features.standards=true")
    svc = app.state.service
    svc.progress.ensure("sq_std", "reps", 8)
    from datetime import datetime
    svc.progress._change("sq_std", 10, "better", "b", datetime.now())
    assert plans.run_summary(svc, app.state.runner.catalog(), app.state.runner.run)["items"][0]["standard"]
    assert svc.progress.undo("sq_std", "b")
    assert plans.run_summary(svc, app.state.runner.catalog(), app.state.runner.run)["items"][0]["standard"] == ""


def test_off(tmp_path, monkeypatch):
    app = make(tmp_path, monkeypatch, on=False)
    page = TestClient(app, base_url="http://127.0.0.1").get("/rest").text
    assert 'id="session"' not in page and 'class="reps-table"' in page
