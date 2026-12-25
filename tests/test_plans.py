"""v4 A1：設為本週計畫、首頁「今天」。"""

import json
from datetime import datetime
from html import unescape

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web import plans
from coach.web.app import create_app
from coach.web.routes import catalog
from coach.web.workout_plan import DAY_NAMES

HEAD = {"X-Coach-Plan": "1"}
MONDAY = datetime(2026, 12, 21, 9, 0)


def make(tmp_path, monkeypatch, *cli):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=list(cli))
    c = TestClient(create_app(svc), base_url="http://127.0.0.1")
    c.svc = svc
    return c


@pytest.fixture
def client(tmp_path, monkeypatch):
    i18n.set_lang("zh_TW")
    yield make(tmp_path, monkeypatch)
    i18n.set_lang("zh_TW")


def item(card="sq_chair", **kw):
    return {"card": card, "sets": 2, "target": 8, "unit": "reps", "rest_s": 90, "bonus": True} | kw


def body(*days, **kw):
    return {"source": "rules", "days": [{"weekday": d, "items": [item()]} for d in days or ("monday",)]} | kw


def save(client, payload):
    return client.post("/api/plan/activate", json=payload, headers=HEAD)


def test_generated_plan_can_be_activated_and_shows_up_at_home(client):
    """跟 planner.js 送的一樣：產生 → 設為本週計畫 → 首頁。"""
    made = client.post("/api/workout-plan", json={"use_ai": False, "days": 3}, headers=HEAD).json()
    keys = ("sets", "target", "unit", "rest_s", "bonus")
    payload = {"source": made["source"], "days": [
        {"weekday": d["weekday"], "items": [{"card": e["id"]} | {k: e[k] for k in keys} for e in d["exercises"]]}
        for d in made["days"]]}
    assert i18n.t("today.none") in client.get("/").text
    r = save(client, payload)
    assert r.status_code == 200
    stored = json.loads((client.svc.data_dir / "plans" / "active.json").read_text(encoding="utf-8"))
    assert stored["id"] == r.json()["id"] and stored["days"] == payload["days"] and stored["created"]
    home = client.get("/").text
    assert home.index('id="today"') < home.index("duel")                      # 在首頁最上面
    assert i18n.t("today.none") not in home and "/static/generated/mannequin/" in home


def test_today_or_the_next_training_day(client):
    save(client, body("monday", "thursday"))
    plan, broken = plans.load(client.svc, catalog())
    assert not broken
    for offset, is_today, day in ((0, True, "monday"), (1, False, "thursday"), (3, True, "thursday"),
                                  (4, False, "monday"), (6, False, "monday")):
        t = plans.today(plan, catalog(), MONDAY.replace(day=21 + offset))
        assert (t["is_today"], t["day"]) == (is_today, i18n.t(f"planner.day.{day}")), offset


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_home_block_on_training_and_rest_days(client, lang):
    i18n.set_lang(lang)
    today = datetime.now().weekday()
    save(client, body(DAY_NAMES[today]))
    page = unescape(client.get("/").text)
    assert i18n.t("today.start") in page and 'href="/variation/sq_chair"' in page
    assert catalog()["sq_chair"].names[lang] in page and "today." not in page
    save(client, body(DAY_NAMES[(today + 2) % 7]))
    page = unescape(client.get("/").text)
    assert i18n.t("today.start_anyway") in page and "today." not in page


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_saved_plan_with_an_unverified_card_gets_a_hint_and_is_kept(client, lang):
    i18n.set_lang(lang)
    save(client, body(DAY_NAMES[datetime.now().weekday()]))
    assert 'id="plan-testing"' not in client.get("/").text
    save(client, {"source": "rules", "days": [
        {"weekday": "monday", "items": [item()]}, {"weekday": "friday", "items": [item("lr_bent"), item("lr_bent")]}]})
    before = plans.path_of(client.svc).read_bytes()
    page = unescape(client.get("/").text)
    name = catalog()["lr_bent"].names[lang]
    assert i18n.t("today.testing", cards=name) in page and i18n.t("today.testing_fix") in page
    assert plans.path_of(client.svc).read_bytes() == before


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_unverified_cards_are_marked_but_can_be_practised(client, lang):
    i18n.set_lang(lang)
    tag = f">{i18n.t('web.testing')}</span>"
    assert client.get("/exercise/leg_raise").text.count(tag) == 3
    assert client.get("/exercise/plank").text.count(tag) == 1 and tag not in client.get("/exercise/squat").text
    page = client.get("/variation/bu_std").text
    assert tag in page and i18n.t("web.testing.help") in page and 'action="/api/start"' in page
    assert tag not in client.get("/variation/jj_step").text


def test_minutes_estimate():
    cat = catalog()
    one = [plans.Item(**item(sets=1, target=20, rest_s=600))]
    assert plans.minutes(one, cat) == round((20 * plans.REP_S + plans.SETUP_S) / 60)   # 最後一組之後不算休息
    hold = [plans.Item(**item("pl_knee", unit="seconds", sets=2, target=15, rest_s=90))]
    assert plans.minutes(hold, cat) == round((30 + 90 + 2 * plans.SETUP_S) / 60)


@pytest.mark.parametrize("bad", [
    {"source": "other"}, {"days": []}, {"extra": 1},
    {"days": [{"weekday": "someday", "items": [item()]}]},
    {"days": [{"weekday": "monday", "items": []}]},
    {"days": [{"weekday": "monday", "items": [item()]}] * 2},
    *({"days": [{"weekday": "monday", "items": [i]}]} for i in (
        item("nope"), item("../x"), item(sets=0), item(sets=99), item(target=-1), item(target=True), item(rest_s=9999),
        item(unit="seconds"), item("pl_knee"), item(more=1)))])
def test_invalid_plans_are_rejected_and_keep_the_old_one(client, bad):
    save(client, body("friday"))
    before = plans.path_of(client.svc).read_bytes()
    assert save(client, body() | bad).status_code == 422
    assert plans.path_of(client.svc).read_bytes() == before


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe\x00", b"[]", b'{"id":"x"}',
                                     json.dumps(body() | {"id": "x", "created": "x", "days": [
                                         {"weekday": "monday", "items": [item("removed_card")]}]}).encode()])
def test_broken_file_never_breaks_the_home_page(client, content):
    p = plans.path_of(client.svc)
    p.parent.mkdir(parents=True)
    p.write_bytes(content)
    r = client.get("/")
    assert r.status_code == 200 and i18n.t("today.broken") in r.text
    assert save(client, body()).status_code == 200                              # 重新建立就好
    assert i18n.t("today.broken") not in client.get("/").text


def test_only_this_site_can_change_the_plan(client):
    assert client.post("/api/plan/activate", json=body()).status_code == 403
    assert client.post("/api/plan/activate", json=body(),
                       headers=HEAD | {"Origin": "https://other.example"}).status_code == 403
    phone = TestClient(client.app, base_url="https://demo.trycloudflare.com")
    assert phone.post("/api/plan/activate", json=body(), headers=HEAD).status_code == 403
    assert not plans.path_of(client.svc).exists()


def test_flag_off_hides_everything(tmp_path, monkeypatch):
    c = make(tmp_path, monkeypatch, "features.plan_runner=false")
    assert 'id="today"' not in c.get("/").text and "plan-activate" not in c.get("/planner").text
    assert save(c, body()).status_code == 404
    on = make(tmp_path, monkeypatch)
    assert "plan-activate" in on.get("/planner").text
