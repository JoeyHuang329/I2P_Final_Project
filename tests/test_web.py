"""網頁（v1 程式碼包 B；05 P7：全流程可走完；06 R1：不碰鍵盤完成一組）。"""

import time

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web.app import create_app

PAGES = ["/", "/exercise/pushup", "/exercise/squat", "/exercise/plank", "/exercise/burpee", "/exercise/leg_raise", "/exercise/jack", "/live"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", cli=["web.synthetic_seconds=10"], realtime=False,
                        audio=False)
    with TestClient(create_app(svc), base_url="http://127.0.0.1") as c:
        c.svc = svc
        yield c
    svc.stop(wait=True)
    i18n.set_lang("zh_TW")


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_pages_render_in_both_languages(client, lang):
    i18n.set_lang(lang)
    from coach.catalog import load_catalog
    for p in PAGES + [f"/variation/{v}" for v in load_catalog()]:
        r = client.get(p)
        assert r.status_code == 200, p
        assert "web." not in r.text, (p, "untranslated key")
    assert client.get("/variation/nope").status_code == 404


def test_health_reports_every_check(client):
    h = client.get("/health").json()
    ids = [c["id"] for c in h["checks"]]
    assert ids == ["catalog", "knowledge", "assets", "voice", "model", "camera", "calibration",
                   "font", "data"]
    assert all(c["label"] and (c["ok"] or c["fix_text"]) for c in h["checks"])


def test_full_flow_mouse_only(client):
    """首頁 → 動作 → 卡片 → 開始 → 進行中 → 結算，全部是連結或按鈕（R1）。"""
    assert 'href="/exercise/pushup"' in client.get("/").text
    assert 'href="/variation/pu_incline"' in client.get("/exercise/pushup").text
    r = client.post("/api/start", data={"variation": "pu_incline", "source": "synthetic"},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/live"
    s = client.svc.wait(60)
    sid = client.svc.current_id
    page = client.get(f"/summary/{sid}").text
    assert f"{s['reps_valid']}<small>/{s['reps_attempted']}" in page
    assert "/static/generated/muscles/pu_incline_front.png" in page


def test_stop_redirects_to_summary(client):
    client.post("/api/start", data={"variation": "sq_std", "source": "synthetic"})
    time.sleep(0.3)
    r = client.post("/api/stop", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/summary/")
    assert client.get(r.headers["location"]).status_code == 200


def test_streams(client):
    client.post("/api/start", data={"variation": "pu_std", "source": "synthetic"})
    client.svc.wait(60)
    r = client.get("/stream.mjpg?max_frames=1")
    assert r.status_code == 200 and b"Content-Type: image/jpeg" in r.content
    r = client.get("/events?max_s=0.2")
    assert r.status_code == 200 and r.text.startswith("data: ")


def test_language_switch(client):
    client.post("/api/lang", data={"lang": "en", "back": "/"})
    assert i18n.get_lang() == "en"
    assert "Choose an exercise" in client.get("/").text


def test_replay_mode_lists_and_plays_a_recording(client, tmp_path):
    """錄播模式：錄一組（相機設定換成合成來源）→ 首頁列出 → 播放 → 結算的次數相同。"""
    svc = client.svc
    svc.start("pu_std", source="camera", extra_cli=[
        "source.kind=synthetic", "source.synthetic.seconds=10", "recording.enabled=true",
        "recording.save_video=false"])
    rec = svc.wait(60)
    d = rec["recording_dir"]
    assert d and (tmp_path / "sessions").exists()
    home = client.get("/").text
    name = d.replace("\\", "/").rsplit("/", 1)[-1]
    assert name in home
    r = client.post("/api/replay", data={"session": name}, follow_redirects=False)
    assert r.status_code == 303
    rep = svc.wait(60)
    assert rep["source"] == "replay"
    assert (rep["reps_valid"], rep["reps_attempted"]) == (rec["reps_valid"], rec["reps_attempted"])


def test_calibrate_button_returns_home_with_message(client):
    r = client.post("/api/calibrate", follow_redirects=False)
    assert r.headers["location"] == "/live?mode=calibrate"
    client.svc.wait(60)
    r = client.get(f"/summary/{client.svc.current_id}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/?msg=calib_")


def test_judge_profile_hides_debug_controls(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="judge", cli=["source.kind=synthetic",
                                              "perception.tier1.backend=synthetic"], audio=False)
    with TestClient(create_app(svc), base_url="http://127.0.0.1") as c:
        page = c.get("/variation/pu_std").text
        assert 'value="synthetic"' not in page and 'data-idle="60"' in page


def test_cross_site_control_is_rejected(client):
    r=client.post("/api/start", data={"variation":"sq_std"}, headers={"Origin":"https://other.example"})
    assert r.status_code == 403
    assert not client.svc.running


def test_bad_replay_path_and_language(client):
    assert client.post("/api/start", data={"variation":"sq_std","source":"replay","replay":"../other"}).status_code == 400
    assert client.post("/api/replay", data={"session":"../other"}).status_code == 404
    assert client.post("/api/lang", data={"lang":"bad"}).status_code == 400
    r=client.post("/api/lang", data={"lang":"en","back":"//other.example"}, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_recording_helpers_use_configured_root_and_ignore_incomplete(tmp_path):
    import json

    from coach.web.routes import _replays, _summary_from_disk

    root = tmp_path / "custom"
    for sid, status in [("complete","complete"),("pending","recording")]:
        d = root / sid
        d.mkdir(parents=True)
        (d / "tier1.npz").touch()
        (d / "meta.json").write_text(json.dumps(dict(schema_ver=1, status=status,
            session={"variation":"sq_std"}, summary={"reps_valid":4})))
    assert [r["dir"] for r in _replays(root)] == ["complete"]
    assert _summary_from_disk(root, "complete")["reps_valid"] == 4
    assert _summary_from_disk(root, "pending") is None
