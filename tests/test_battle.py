from types import SimpleNamespace as Object
from unittest.mock import patch

from fastapi.testclient import TestClient

from coach.app.battle import Battle
from coach.app.engine_service import EngineService
from coach.web.ai_setup import Setup
from coach.web.app import create_app


def rep(valid):
    return Object(kind="rep", rep=Object(valid=valid))


def test_combo_and_victory():
    fight = Battle(1)
    fight.update([rep(True), rep(True), rep(False)])
    assert (fight.hp, fight.combo, fight.best, fight.damage) == (38, 0, 2, 0)
    fight.update([rep(True)] * 12)
    assert fight.hp == 0 and fight.hits == 6 and fight.damage == 2
    result = fight.snapshot()
    fight.update([rep(False)])
    assert fight.snapshot() == result
    assert Battle(5).max_hp == 140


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
            assert svc.status()['battle'] == f and f['hp'] < f['max_hp']
            page = c.get('/summary/'+svc.current_id)
            assert 'id="arena"' in page.text and 'id="coach-review"' in page.text
            assert '?battle=1#challenge' in page.text
            preview = c.post('/api/coach-analysis/' + svc.current_id,
                             headers={'X-Coach-Review':'1', 'X-Coach-Preview':'1'})
            assert 'battle' in preview.json()['facts'][0]
        finally:
            release.set()
            svc.stop()
