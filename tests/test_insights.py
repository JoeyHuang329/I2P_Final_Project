import json
from pathlib import Path

import numpy as np
import pytest

from coach.recording.insights import analyze, distance, history, load_pose, trajectory


def make_session(root, sid, subject='s01', card='sq_std', condition='normal', complete=True):
    p = root / sid
    p.mkdir(parents=True)
    t = np.linspace(0, 6, 181)
    xy = np.zeros((len(t), 33, 2), dtype=np.float32)
    xy[:] = [.5, .5]
    xy[:, 11] = [.44, .25]; xy[:, 12] = [.56, .25]
    xy[:, 23] = [.45, .50]; xy[:, 24] = [.55, .50]
    xy[:, 25] = [.45, .70]; xy[:, 26] = [.55, .70]
    xy[:, 27] = [.45, .90]; xy[:, 28] = [.55, .90]
    xy[:, 25:27, 0] += .04 * np.sin(t * np.pi)[:, None]
    np.savez_compressed(p / 'tier1.npz', skeleton='mediapipe33', ts=t, kp2d=xy,
                        vis=np.ones((len(t), 33)), ok=np.ones(len(t), bool), image_wh=[1280, 720])
    meta = {'schema_ver': 1, 'status': 'complete' if complete else 'recording',
            'session': {'subject_id': subject, 'exercise': 'squat', 'variation': card,
                        'view': 'lateral', 'condition': condition},
            'summary': {'reps_valid': 1, 'reps_attempted': 2},
            'stats': {'frames': len(t), 'frames_with_pose': len(t)}}
    (p / 'meta.json').write_text(json.dumps(meta))
    a = {'index': 1, 'valid': True, 't_start': 0.5, 't_end': 2.5, 'reasons': []}
    b = {'index': 2, 'valid': False, 't_start': 3., 't_end': 5., 'reasons': ['HALF_REP']}
    (p / 'events.jsonl').write_text('\n'.join(json.dumps({'kind':'rep', 'rep': r}) for r in (b, a)))
    return p, a


def test_history_and_reference(tmp_path):
    p, _ = make_session(tmp_path, '2026-01-01_000000')
    make_session(tmp_path, '2026-01-02_000000', subject='s02')
    make_session(tmp_path, '2026-01-03_000000', condition='half')
    make_session(tmp_path, '2026-01-04_000000', complete=False)
    current, _ = make_session(tmp_path, '2026-01-05_000000')
    rows = history(tmp_path)
    assert len(rows) == 4 and rows[0]['rate'] == 50
    a = analyze(tmp_path, current.name)
    assert a['reference']['session_id'] == p.name
    assert not a['reference']['same_session']
    assert [r['index'] for r in a['reps']] == [1, 2]
    assert a['reps'][0]['deviation'] == 0
    assert a['reps'][1]['reasons'] == ['HALF_REP']
    assert 'range of motion' in a['advice'][0]
    json.dumps(a, allow_nan=False)


def test_first_session(tmp_path):
    p, _ = make_session(tmp_path, 'a')
    a = analyze(tmp_path, p.name)
    assert a['reference']['same_session']
    assert analyze(tmp_path, '../a') is None


def test_occlusion(tmp_path):
    p, r = make_session(tmp_path, 'a')
    t, x, v, ok = load_pose(p)
    v[:, 11] = 0
    assert trajectory((t, x, v, ok), r) is None


def test_translation_scale(tmp_path):
    p, r = make_session(tmp_path, 'a')
    t, x, v, ok = load_pose(p)
    a = trajectory((t, x, v, ok), r)
    b = trajectory((t, 1.5*x + [150, 90], v, ok), r)
    assert a.shape == (48, 12, 2)
    assert distance(a,b) == pytest.approx(0, abs=1e-6)


def test_missing_pose(tmp_path):
    p, _ = make_session(tmp_path, 'a')
    (p/'tier1.npz').unlink()
    a = analyze(tmp_path, p.name)
    assert a['reference'] is None and all(r['clip'] is None for r in a['reps'])


def test_empty(tmp_path):
    assert history(tmp_path) == []
    assert analyze(tmp_path, 'nothing') is None


def test_route(tmp_path):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates
    from fastapi.testclient import TestClient

    from coach.web.insights_routes import router
    root = tmp_path / 'sessions'
    p, _ = make_session(root, 'a')
    templates = tmp_path / 'templates'; templates.mkdir()
    (templates / 'base.html').write_text('{% block title %}{% endblock %}{% block page %}{% endblock %}{% block main %}{% endblock %}')
    original = Path(__file__).resolve().parents[1] / 'src/coach/web/templates/insights.html'
    (templates / 'insights.html').write_text(original.read_text(encoding='utf-8'), encoding='utf-8')
    app = FastAPI(); app.include_router(router)
    app.state.templates = Jinja2Templates(directory=str(templates))
    app.state.service = SimpleNamespace(data_dir=tmp_path, cfg=SimpleNamespace(recording=SimpleNamespace(dir_name='sessions')), running=False)
    client = TestClient(app)
    assert client.get('/insights').status_code == 200
    assert client.get('/api/insights/a').json()['reference']['same_session']
    assert client.get('/api/insights/unknown').status_code == 404

