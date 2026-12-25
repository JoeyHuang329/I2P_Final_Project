from types import SimpleNamespace as Object
from unittest.mock import patch

from fastapi.testclient import TestClient

from coach.app.battle import Battle, with_totals
from coach.app.engine_service import EngineService
from coach.web.ai_setup import Setup
from coach.web.app import create_app


def rep(valid):
    return Object(kind="rep", rep=Object(valid=valid))


def test_combo_and_victory():
    fight = Battle(1)
    fight.update([rep(True), rep(True), rep(False)])
    assert (fight.hp, fight.combo, fight.best, fight.damage) == (38, 0, 2, 0)
    fight.update([rep(True)] * 4)                              # 10 + 12 + 14 + the last 2
    assert (fight.defeated, fight.stage, fight.level, fight.damage) == ([1], 2, 2, 2)
    assert fight.hp == fight.max_hp == 80 and fight.combo == 4 and fight.total_damage == 60
    fight.update([rep(True)])                                  # the combo carries over to the next boss
    assert (fight.hp, fight.combo, fight.damage) == (62, 5, 18)
    fight.update([rep(False)])                                 # only a rejected rep resets it
    assert (fight.hp, fight.combo, fight.best, fight.hits) == (62, 0, 5, 7)


def test_gauntlet_example_from_the_design():
    fight = Battle(2)
    fight.update([rep(True)] * 30)
    assert fight.defeated == [2, 3, 4, 5] and fight.level == 5 and fight.stage == 5
    assert (fight.hp, fight.best, fight.total_damage) == (20, 30, 560)
    fight.update([rep(True)])
    assert fight.defeated == [2, 3, 4, 5, 5] and fight.level == 5 and fight.hp == 140
    assert Battle(3, hp_base=10, hp_per_level=5).max_hp == 25


def test_hold_defeats_several_bosses_in_one_update():
    fight = Battle(1)
    fight.update([], 30.0)
    assert fight.hits == fight.best == 10 and fight.defeated == [1, 2]


def test_results_from_before_the_gauntlet_still_read():
    old = dict(level=2, hp=0, max_hp=80, combo=6, best=6, hits=6, damage=10, events=6)
    assert with_totals(old) == old | dict(start_level=2, stage=1, defeated=[2], total_damage=80)
    assert with_totals(old | dict(hp=30))["defeated"] == []
    new = Battle(2).snapshot()
    assert with_totals(new) == new


def test_level_can_be_chosen(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", cli=["web.synthetic_seconds=1", "battle.hp_base=100"], realtime=False, audio=False)
    with TestClient(create_app(svc), base_url="http://127.0.0.1", follow_redirects=False) as c:
        page = c.get("/variation/sq_std").text
        assert 'value="2" checked> Lv 2' in page and page.count('name="battle_level"') == 5      # the card's difficulty
        assert 'value="4" checked> Lv 4' in c.get("/variation/sq_std?battle=1&level=4").text
        assert 'value="2" checked> Lv 2' in c.get("/variation/sq_std?battle=1&level=9").text
        base = dict(variation="sq_std", source="synthetic", battle="1")
        for bad in ("0", "6", "-1"):
            assert c.post("/api/start", data=base | {"battle_level": bad}).status_code == 400
        assert not svc.running and svc.current_id is None
        for extra, level in (({"battle_level": "4"}, 4), ({}, 2)):                                # old links have no level
            c.post("/api/start", data=base | extra)
            fight = svc.wait(60)["battle"]
            assert fight["start_level"] == fight["level"] == level and fight["max_hp"] == 100 + 20 * level
        c.post("/api/start", data=dict(variation="sq_std", source="synthetic", battle_level="4"))
        assert "battle" not in svc.wait(60)                                                       # not ticked


def test_effective_time_only():
    fight = Battle(3)
    for t in [0, 2.99, 3, 3, 3, 6.01]:
        fight.update([], t)
    assert fight.hits == 2 and fight.combo == 2
    fight.update([Object(kind='hold_break')], 6.01)
    assert fight.combo == 0
    fight.update([], 9.01)
    assert fight.damage == 10 and fight.hits == 3


def test_battle_during_model_download(tmp_path, monkeypatch):
    from threading import Event
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", cli=["web.synthetic_seconds=12"], realtime=False, audio=False)
    started, release = Event(), Event()
    def download(*args):
        started.set()
        release.wait(90)
    with TestClient(create_app(svc), base_url="http://127.0.0.1") as c, patch('coach.web.ai_setup.ensure_server'), \
         patch('coach.web.ai_setup.installed_models',return_value=set()), \
         patch('coach.web.ai_setup.pull_model',side_effect=download):
        setup = c.app.state.ai_setup = Setup(tmp_path)
        assert setup.start("gemma") and started.wait(5)
        try:
            assert 'name="battle"' in c.get('/variation/sq_std?battle=1').text
            r = c.post('/api/start',data=dict(variation='sq_std', source='synthetic',battle='1'))
            assert 'id="arena"' in r.text and 'id="battle-download"' in r.text
            s = svc.wait(60)
            assert s and s['reps_valid'] > 0, svc.last_error
            f = s['battle']
            assert setup.running and 0 < f['hits'] <= s['reps_valid']
            assert svc.status()['battle'] == f and f['total_damage'] > 0
            page = c.get('/summary/'+svc.current_id)
            assert 'id="arena"' in page.text and 'id="coach-review"' in page.text
            assert '?battle=1&level=2#challenge' in page.text and 'id="battle-result"' in page.text
            preview = c.post('/api/coach-analysis/' + svc.current_id,
                             headers={'X-Coach-Review':'1', 'X-Coach-Preview':'1'})
            assert f"{f['total_damage']} total damage" in preview.json()['facts'][0]
        finally:
            release.set()
            svc.stop()
