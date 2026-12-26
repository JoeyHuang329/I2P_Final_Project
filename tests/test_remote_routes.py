"""手機鏡頭的網頁端（v4 W1）：誰進得來、/ws/cam 協定、Content-Type、vendor 檔案。"""

import hashlib
import json
import mimetypes
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web import access
from coach.web.app import WEB_DIR, create_app

TUNNEL = "https://demo-words.trycloudflare.com"
ORIGIN = {"Origin": TUNNEL}
WS = TUNNEL.replace("https", "wss") + "/ws/cam"     # 相對網址會被 TestClient 接到 testserver


def make(tmp_path, monkeypatch, on=True, base=TUNNEL):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("COACH_MODELS_DIR", str(tmp_path / "models"))
    (tmp_path / "models").mkdir(exist_ok=True)
    (tmp_path / "models" / "pose_landmarker_full.task").write_bytes(b"model")
    svc = EngineService(audio=False, cli=[f"features.phone_camera={str(on).lower()}",
                                          "recording.enabled=false"])
    c = TestClient(create_app(svc), base_url=base)
    c.svc, c.token = svc, c.app.state.phone_token
    return c


@pytest.fixture
def phone(tmp_path, monkeypatch):
    c = make(tmp_path, monkeypatch)
    yield c
    c.svc.stop()
    i18n.set_lang("zh_TW")


# ─────────────── 存取控制 ───────────────
def test_tunnel_only_reaches_the_phone_page_and_its_files(phone):
    k = phone.token
    assert phone.get(f"/cam?k={k}").status_code == 200
    for p in access.ASSET_PATHS - {"/models/pose_landmarker_lite.task"}:
        assert phone.get(p).status_code == 200, p
    for p in ("/", "/live", "/insights", "/planner", "/health", "/api/status", "/events", "/stream.mjpg",
              "/static/app.js", "/static/vendor/mediapipe/NOTICE", "/static/vendor/mediapipe/../../app.js",
              "/models/pose_landmarker_heavy.task", "/variation/sq_std", "/nope"):
        assert phone.get(f"{p}?k={k}").status_code == 403, p
    r = phone.post(f"/api/start?k={k}", data={"variation": "sq_std", "source": "remote"}, headers=ORIGIN)
    assert r.status_code == 403 and not phone.svc.running


def test_token_is_required_and_random(phone, tmp_path, monkeypatch):
    for url in ("/cam", "/cam?k=", "/cam?k=wrong", "/cam?k=%E4%B8%AD"):
        assert phone.get(url).status_code == 403, url
    other = make(tmp_path, monkeypatch)
    assert other.token != phone.token and len(phone.token) >= 16


def test_flag_off_closes_everything(tmp_path, monkeypatch):
    off = make(tmp_path, monkeypatch, on=False)
    assert off.get(f"/cam?k={off.token}").status_code == 403
    with pytest.raises(WebSocketDisconnect), off.websocket_connect(f"{WS}?k={off.token}", headers=ORIGIN):
        pass
    local = make(tmp_path, monkeypatch, on=False, base="http://127.0.0.1")
    assert local.get("/cam").status_code == 404
    assert local.get("/models/pose_landmarker_full.task").status_code == 404
    assert 'value="remote"' not in local.get("/variation/sq_std").text
    r = local.post("/api/start", data={"variation": "sq_std", "source": "remote"})
    assert r.status_code == 400 and not local.svc.running


def test_local_host_behind_a_proxy_is_not_local():
    assert access.is_local({"host": "127.0.0.1:8765"}) and access.is_local({"host": "[::1]:8765"})
    assert not access.is_local({"host": "localhost:8765", "cf-ray": "x"})
    for h in ("", "evil.test", "127.0.0.1.evil.test", "192.168.1.5:8765", "[bad"):
        assert not access.is_local({"host": h}), h


def test_same_origin_ignores_scheme_only_behind_the_tunnel():
    tunnel = {"host": "a.trycloudflare.com"}
    assert access.same_origin(tunnel | {"origin": "https://a.trycloudflare.com"}, "http")
    for bad in ("https://b.trycloudflare.com", "null", "", "https://a.trycloudflare.com.evil.test"):
        assert not access.same_origin(tunnel | {"origin": bad}, "http"), bad
    local = {"host": "127.0.0.1:8765"}
    assert access.same_origin(local | {"origin": "http://127.0.0.1:8765"}, "ws")
    assert not access.same_origin(local | {"origin": "https://127.0.0.1:8765"}, "http")
    assert not access.same_origin(local | {"origin": "http://127.0.0.1:1"}, "http")


def test_link_opened_from_a_chat_app_works_but_cross_site_post_does_not(tmp_path, monkeypatch, phone):
    h = {"Sec-Fetch-Site": "cross-site"}
    assert phone.get(f"/cam?k={phone.token}", headers=h).status_code == 200
    local = make(tmp_path, monkeypatch, base="http://127.0.0.1")
    assert local.get("/live", headers=h).status_code == 403


# ─────────────── 頁面 ───────────────
@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_cam_page_in_both_languages(phone, lang):
    r = phone.get(f"/cam?k={phone.token}&lang={lang}")
    assert "web." not in r.text and i18n.t("web.cam.start", lang) in r.text
    csp = r.headers["content-security-policy"]
    assert csp == "connect-src 'self' ws://demo-words.trycloudflare.com wss://demo-words.trycloudflare.com"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "EventSource" not in (WEB_DIR / "static" / "cam.js").read_text("utf-8")


def test_content_types_do_not_depend_on_the_registry(phone, monkeypatch):
    monkeypatch.setattr(mimetypes, "guess_type", lambda *a, **k: ("text/plain", None))
    for path, want in (("/static/cam.js", "text/javascript"),
                       (f"{access.VENDOR}/vision_bundle.mjs", "text/javascript"),
                       (f"{access.VENDOR}/wasm/vision_wasm_internal.wasm", "application/wasm")):
        assert phone.get(path).headers["content-type"].split(";")[0] == want


def test_vendored_files_are_the_published_ones():
    d = WEB_DIR / "static" / "vendor" / "mediapipe"
    want = json.loads((d / "VENDOR.json").read_text("utf-8"))["sha256"]
    have = {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in d.rglob("*") if p.is_file() and p.name != "VENDOR.json"}
    assert have == want


# ─────────────── /ws/cam ───────────────
def _lm(ts):
    return {"t": "lm", "ts": ts, "k": [[0.5, 0.5, 0.9]] * 33, "w3": None, "luma": 90}


def _until(ws, pred):
    for _ in range(200):
        m = ws.receive_json()
        if pred(m):
            return m
    raise AssertionError("message not received")


@pytest.mark.parametrize("query,headers", [
    ("", ORIGIN), ("k=wrong", ORIGIN), ("k={k}", {}), ("k={k}", {"Origin": "https://evil.test"})])
def test_websocket_checks_token_and_origin(phone, query, headers):
    with pytest.raises(WebSocketDisconnect):
        with phone.websocket_connect(WS + "?" + query.format(k=phone.token), headers=headers):
            pass


def test_websocket_protocol_and_bad_data(phone):
    with phone.websocket_connect(f"{WS}?k={phone.token}", headers=ORIGIN) as ws:
        ws.send_json({"t": "hello", "w": 1280, "h": 720})
        for bad in ("{", "[]", "1", '{"t":"x"}', '{"t":"lm"}', '{"t":"lm","ts":NaN,"k":null}', "x" * 20_000,
                    "[" * 9_000, '{"t":"hello","w":-1,"h":2}', '{"t":"ping","c0":"a"}'):
            ws.send_text(bad)
        ws.send_bytes(b"\x00\x01")
        ws.send_json(_lm(1000))
        ws.send_json({"t": "ping", "c0": 12.5})
        assert _until(ws, lambda m: m["t"] == "pong")["c0"] == 12.5
        assert phone.svc.remote.pending() == 1 and phone.svc.remote.size == (1280, 720)
    assert not phone.svc._subs                              # 斷線後不留訂閱


def test_second_phone_replaces_the_first(phone):
    url = f"{WS}?k={phone.token}"
    with phone.websocket_connect(url, headers=ORIGIN) as a:
        a.send_json({"t": "hello", "w": 1280, "h": 720})
        a.send_json({"t": "ping", "c0": 1})
        _until(a, lambda m: m["t"] == "pong")
        time.sleep(0.15)
        with phone.websocket_connect(url, headers=ORIGIN) as b:
            b.send_json({"t": "hello", "w": 720, "h": 1280})
            with pytest.raises(WebSocketDisconnect) as e:
                _until(a, lambda m: False)
            assert e.value.code == 4409


def test_counts_come_back_on_the_same_socket_without_private_fields(phone):
    from test_remote_source import _synthetic_poses, to_json

    with phone.websocket_connect(f"{WS}?k={phone.token}", headers=ORIGIN) as ws:
        ws.send_json({"t": "hello", "w": 1280, "h": 720})
        phone.svc.start("pu_std", source="remote")
        for i, p in enumerate(_synthetic_poses(seconds=14)):
            ws.send_text(to_json(p))
            if i % 50 == 0:
                time.sleep(0.05)
        rep = _until(ws, lambda m: m["t"] == "ev" and m["e"]["type"] == "rep")["e"]
        assert rep["index"] == 1 and "valid" in rep
        time.sleep(1.0)
        s = phone.svc.stop()
        done = _until(ws, lambda m: m["t"] == "ev" and m["e"]["type"] == "done")
        assert done == {"t": "ev", "e": {"type": "done"}}
    assert s["reps_attempted"] >= 2


def test_phone_event_filter():
    from coach.web.remote_routes import phone_event
    e = phone_event({"type": "status", "state": "running", "recording_dir": "D:/x", "session_id": "s"})
    assert e == {"type": "status", "state": "running"}
    assert phone_event({"type": "error", "detail": "path"}) == {"type": "error"}
    assert phone_event({"type": "calib"}) is None


def test_real_uvicorn_server_speaks_websocket(phone):
    """TestClient 不經過 uvicorn；這裡確認裝了 websockets 之後，真的伺服器能升級連線、標頭判斷也一致。"""
    import socket
    import threading

    import uvicorn
    from websockets.exceptions import InvalidStatus
    from websockets.sync.client import connect

    sock = socket.create_server(("127.0.0.1", 0))
    url = f"127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(phone.app, log_level="warning", ws_max_size=65536))
    th = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    th.start()
    try:
        # 模擬 Tunnel：Host 是公開網址、Origin 是 https、伺服器收到的是 http
        forwarded = {"X-Forwarded-Proto": "https", "Cf-Ray": "x"}
        host = "demo-words.trycloudflare.com"
        for k, code in ((phone.token, None), ("wrong", 403)):
            ws = connect(f"ws://{host}/ws/cam?k={k}", sock=socket.create_connection(tuple(
                (h, int(p)) for h, p in [url.split(":")])[0]), origin=TUNNEL,
                additional_headers=forwarded, proxy=None)
            if code is None:
                with ws:
                    ws.send(json.dumps({"t": "hello", "w": 1280, "h": 720}))
                    ws.send(json.dumps(_lm(1000)))
                    ws.send(json.dumps({"t": "ping", "c0": 7}))
                    while json.loads(ws.recv(timeout=5))["t"] != "pong":
                        pass
                assert phone.svc.remote.pending() == 1
    except InvalidStatus as e:
        assert k == "wrong" and e.response.status_code == code
    else:
        pytest.fail("a wrong token was accepted")
    finally:
        server.should_exit = True
        th.join(timeout=10)
