"""v4 AU1：Google 登入（docs/v4/E15 §2.5）。沒有一題會連到 Google。"""

import json
import re
import time

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web import auth, hub
from coach.web.app import create_app

CID = "1234567890-abc.apps.googleusercontent.com"
LOCAL = "http://localhost:8765"
HTML = {"accept": "text/html"}


def make(tmp_path, monkeypatch, *cli, cid=CID):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("COACH_GOOGLE_CLIENT_ID", raising=False)
    i18n.set_lang("zh_TW")
    svc = EngineService(profile="synthetic", audio=False, realtime=False,
                        cli=["features.players=true", "features.google_login=true", f"auth.google_client_id={cid}", "web.synthetic_seconds=600",
                             "features.phone_camera=true", "features.phone_qr=true", *cli])
    a = create_app(svc)
    if a.state.auth is not None:
        a.state.auth.verify = lambda token, audience: json.loads(token) | {"aud": audience}         # 假的 Google
    return a


@pytest.fixture
def app(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch)
    yield a
    hub.shutdown(a)
    i18n.set_lang("zh_TW")


def browser(app, base=LOCAL):
    return TestClient(app, base_url=base, follow_redirects=False)


def sign_in(web, sub="1001", name="王小明", nonce=None, csrf=None, **form):
    page = web.get("/login").text
    m = re.search(r'name="csrf" value="([^"]+)"', page)
    given = m[1] if m else web.cookies.get(auth.CSRF)
    token = json.dumps({"sub": sub, "name": name, "nonce": nonce or given, "email": "secret@example.com", "picture": "https://pic.example/x"})
    return web.post("/auth/google", data={"credential": token, "csrf": csrf or given} | form)


# ─────────────── 登入 ───────────────
def test_sign_in_creates_a_player_and_keeps_only_sub_and_name(app, tmp_path, caplog):
    caplog.set_level("DEBUG")
    web = browser(app)
    r = sign_in(web)
    assert r.status_code == 303 and r.headers["location"] == "/"
    c = next(v for v in r.headers.get_list("set-cookie") if v.startswith(auth.COOKIE))
    assert "HttpOnly" in c and "SameSite=lax" in c and "Max-Age=604800" in c and "Secure" not in c
    p = app.state.hub.players.get(app.state.hub.host)
    assert p.name == "王小明" and p.auth == {"google": "1001"} and "王小明" in web.get("/").text
    files = "".join(f.read_text("utf-8") for f in tmp_path.rglob("*.json"))
    assert "secret@example.com" not in files + caplog.text and "pic.example" not in files + caplog.text
    assert web.cookies.get(auth.COOKIE) not in files                                  # 伺服器只存雜湊


def test_same_account_comes_back_to_the_same_player(app, tmp_path, monkeypatch):
    web = browser(app)
    sign_in(web)
    first = app.state.hub.host
    assert web.post("/auth/logout").status_code == 303 and app.state.hub.host == "s00"
    sign_in(web, name="改了名字")
    assert app.state.hub.host == first and app.state.hub.players.name(first) == "王小明" and len(app.state.hub.players.all()) == 2
    sign_in(web, sub="1002", name="王小明")                                            # 同名不同帳號
    assert app.state.hub.host != first and len(app.state.hub.players.all()) == 3
    again = make(tmp_path, monkeypatch)                                               # 重開伺服器後仍然登入
    with browser(again) as w2:
        w2.cookies = web.cookies
        assert w2.get("/", headers=HTML).status_code == 200 and again.state.hub.host == app.state.hub.host
    hub.shutdown(again)


def test_https_cookies_are_secure(app):
    with TestClient(app, base_url="https://localhost", follow_redirects=False) as web:
        assert all("Secure" in c for c in sign_in(web).headers.get_list("set-cookie") if "Max-Age=0" not in c)


@pytest.mark.parametrize("change", [{"nonce": "someone-elses"}, {"sub": "../x"}, {"sub": ""}])
def test_bad_claims(app, change):
    web = browser(app)
    r = sign_in(web, **change)
    assert r.status_code == 401 and i18n.t("login.failed") in r.text and auth.COOKIE not in web.cookies and len(app.state.hub.players.all()) == 1


def test_csrf(app):
    web = browser(app)
    assert sign_in(web, csrf="x" * 43).status_code == 403
    page = web.get("/login").text
    csrf = re.search(r'name="csrf" value="([^"]+)"', page)[1]
    token = json.dumps({"sub": "1", "nonce": csrf})
    fresh = browser(app)                                                              # 沒有 cookie
    assert fresh.post("/auth/google", data={"credential": token, "csrf": csrf}).status_code == 403
    assert web.post("/auth/google", data={"credential": token, "csrf": csrf}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert app.state.hub.host == "s00"


def test_names_are_cleaned(app):
    web = browser(app)
    sign_in(web, name="<b>A very long name\u202e")
    assert app.state.hub.players.name(app.state.hub.host) == "<b>A very lo" and "<b>A very" not in web.get("/").text
    sign_in(web, sub="9", name="\u200b")
    assert app.state.hub.players.name(app.state.hub.host) == i18n.t("login.no_name")


# ─────────────── 沒登入就看不到 ───────────────
PAGES = ("/", "/insights", "/planner", "/live", "/variation/sq_std", "/api/status", "/events", "/stream.mjpg", "/summary/x", "/rest", "/api/qr")


def test_others_cannot_see_a_linked_player(app):
    app.state.public_url = "https://demo-words.trycloudflare.com"                    # 有 Tunnel 時 /api/qr 才會回東西
    mine, other = browser(app), browser(app)
    sign_in(mine)
    me = app.state.hub.host
    for p in PAGES:
        assert other.get(p, headers=HTML).status_code == 403, p
    assert i18n.t("login.needed") in other.get("/insights", headers=HTML).text
    for p, d in (("/api/start", {"variation": "sq_std", "source": "synthetic"}), ("/api/lang", {"lang": "en"}), ("/api/player/rename", {"name": "x"}), ("/api/stop", {})):
        assert other.post(p, data=d).status_code == 403, p
    assert app.state.hub.players.name(me) == "王小明" and not app.state.hub.training
    assert mine.get("/insights", headers=HTML).status_code == 200
    assert other.post("/auth/guest").status_code == 303 and app.state.hub.host == "s00"
    assert other.get("/", headers=HTML).status_code == 200
    assert other.post("/api/player/select", data={"player": me}).headers["location"] == "/login" and app.state.hub.host == "s00"
    assert "🔒" in other.get("/").text
    assert mine.post("/api/player/select", data={"player": me}).headers["location"] == "/" and app.state.hub.host == me


def test_old_cookies_stop_working(app):
    web = browser(app)
    sign_in(web)
    me, old = app.state.hub.host, web.cookies.get(auth.COOKIE)
    web.post("/auth/logout")
    late = browser(app)
    late.cookies.set(auth.COOKIE, old)
    assert late.post("/api/player/select", data={"player": me}).headers["location"] == "/login"
    sign_in(web)
    assert web.get("/insights", headers=HTML).status_code == 200
    now = time.time()
    app.state.auth.clock = lambda: now + 8 * 86400                                    # 七天到期
    assert web.get("/insights", headers=HTML).status_code == 403


def test_one_account_cannot_open_another(app):
    a, b = browser(app), browser(app)
    sign_in(a)
    pa = app.state.hub.host
    sign_in(b, sub="1002", name="Bob")
    assert a.get("/insights", headers=HTML).status_code == 403                        # 現在輪到 Bob
    assert b.post("/api/player/select", data={"player": pa}).headers["location"] == "/login"


# ─────────────── 接過來、訪客、訓練中 ───────────────
def test_records_are_connected_only_when_asked(app):
    web = browser(app)
    sign_in(web)
    assert app.state.hub.host != "s00" and app.state.hub.players.get("s00").auth is None
    web.post("/auth/logout")
    sign_in(web, sub="2", name="Lin", link="true")
    assert app.state.hub.host == "s00" and app.state.hub.players.get("s00").auth == {"google": "2"} and app.state.hub.players.name("s00") == "Lin"
    sign_in(web, sub="3", name="Eve", link="true")                                    # 已經是別人的：不能再接走
    assert app.state.hub.players.get("s00").auth == {"google": "2"}
    web.post("/auth/logout")                                                          # 全部都連結了：訪客是新的一位
    host = app.state.hub.players.get(app.state.hub.host)
    assert host.auth is None and host.name == i18n.t("player.guest")


def test_nobody_is_switched_while_the_laptop_camera_is_used(app):
    web = browser(app)
    svc = app.state.hub.get("s00").service
    svc.start("sq_std", source="synthetic")
    svc.realtime = True
    r = sign_in(web)
    assert r.status_code == 409 and i18n.t("player.busy") in r.text and auth.COOKIE not in web.cookies
    svc.stop()
    assert len(app.state.hub.players.all()) == 1


# ─────────────── 沒設定、Tunnel、127.0.0.1 ───────────────
@pytest.mark.parametrize("cid", ["", "not-an-id", "evil.example/x.apps.googleusercontent.com"])
def test_nothing_changes_without_a_client_id(tmp_path, monkeypatch, cid):
    a = make(tmp_path, monkeypatch, cid=cid)
    plain = create_app(EngineService(profile="synthetic", audio=False, cli=["features.players=true", "features.phone_camera=true", "features.phone_qr=true"]))
    with browser(a) as web, browser(plain) as p:
        assert web.get("/login").status_code == 404 and web.post("/auth/google", data={"credential": "x", "csrf": "x"}).status_code == 404
        assert web.get("/").text == p.get("/").text and "/login" not in web.get("/").text
    hub.shutdown(a)
    hub.shutdown(plain)


def test_client_id_from_the_environment(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, cid="")
    monkeypatch.setenv("COACH_GOOGLE_CLIENT_ID", CID)
    assert auth.client_id(a.state.service.cfg) == CID
    hub.shutdown(a)


def test_login_page(app):
    with browser(app) as web:
        r = web.get("/login")
        assert CID in r.text and "https://accounts.google.com/gsi/client" in r.text and r.headers["referrer-policy"] == "no-referrer-when-downgrade"
        csp = r.headers["content-security-policy"]
        assert "script-src 'self' https://accounts.google.com/gsi/client;" in csp and "frame-ancestors 'none'" in csp
        assert "accounts.google.com" not in web.get("/").text                         # 其他頁面不載入 Google
        web.post("/api/lang", data={"lang": "en"})
        assert "Sign in" in web.get("/login").text
    with browser(app, "http://127.0.0.1:8765") as web:
        page = web.get("/login").text
        assert 'href="http://localhost:8765/login"' in page and "gsi/client" not in page
    with browser(app, "https://demo-words.trycloudflare.com") as web:
        assert all(web.get(p).status_code == 403 for p in ("/login", "/static/login.js")) and web.post("/auth/google").status_code == 403


# ─────────────── 真的驗證程式，自己簽的 token ───────────────
@pytest.fixture(scope="module")
def signer():
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.auth import crypt, jwt
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(s.Encoding.PEM, s.PrivateFormat.TraditionalOpenSSL, s.NoEncryption())
    public = key.public_key().public_bytes(s.Encoding.PEM, s.PublicFormat.SubjectPublicKeyInfo).decode()

    class Reply:
        status, data, headers = 200, json.dumps({"k1": public}).encode(), {}

    def token(**change):
        now = int(time.time())
        claims = {"iss": "https://accounts.google.com", "aud": CID, "sub": "77", "iat": now - 10, "exp": now + 600} | change
        return jwt.encode(crypt.RSASigner.from_string(pem, "k1"), claims).decode()

    return token, lambda *a, **k: Reply


def test_the_real_check_accepts_a_good_token_and_refuses_the_others(signer):
    token, google = signer
    assert auth.verify(token(), CID, google)["sub"] == "77"
    now = int(time.time())
    for bad in (token(exp=now - 60, iat=now - 600), token(aud="other.apps.googleusercontent.com"), token(iss="https://evil.example"),
                token()[:-8] + "AAAAAAAA", "not a token", ""):
        with pytest.raises(ValueError):
            auth.verify(bad, CID, google)


def test_broken_session_file(app, tmp_path):
    for text in ("{", "[]", '{"x": 1}', '{"x": {"player": 5, "until": 9e12}}'):
        (tmp_path / "auth").mkdir(exist_ok=True)
        (tmp_path / "auth" / "sessions.json").write_text(text, "utf-8")
        assert auth.Auth(tmp_path / "auth", CID, 7)._all == {}


def test_sign_ins_are_limited_in_number(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "MAX_SESSIONS", 5)
    a = auth.Auth(tmp_path / "auth", CID, 7)
    for n in range(9):
        a.open(f"p{n}")
    assert [v["player"] for v in a._all.values()] == ["p4", "p5", "p6", "p7", "p8"]


# ─────────────── 審查找到的問題 ───────────────
def test_rooms_need_the_sign_in_of_a_linked_player(tmp_path, monkeypatch):
    app = make(tmp_path, monkeypatch, "features.rooms=true")
    with browser(app) as mine, browser(app) as other:
        sign_in(mine)
        me = app.state.hub.host
        other.post("/auth/guest")
        room = {"mode": "pve", "card": "sq_std"}
        assert other.post("/api/rooms", data=room | {"players": [me]}).status_code == 403 and not app.state.rooms.all()
        code = other.post("/api/rooms", data=room | {"players": ["s00"]}).headers["location"][-4:]
        for what in ("add", "change"):
            assert other.post(f"/api/room/{code}/member", data={"player": me, "what": what, "source": "synthetic"}).status_code == 403
        assert mine.post(f"/api/room/{code}/member", data={"player": me, "what": "add", "source": "synthetic"}).status_code == 303
        assert other.post(f"/api/room/{code}/member", data={"player": me, "what": "leave"}).status_code == 303
    hub.shutdown(app)


def test_a_slightly_wrong_clock_is_fine(signer):
    token, google = signer
    now = int(time.time())
    assert auth.verify(token(iat=now + 5), CID, google)
    with pytest.raises(ValueError):
        auth.verify(token(iat=now + 60), CID, google)


def test_open_streams_stop_after_signing_out(app):
    import threading
    web = browser(app)
    sign_in(web)
    out = threading.Timer(0.5, web.post, ("/auth/logout",))
    copy = browser(app)
    copy.cookies = web.cookies
    t0 = time.monotonic()
    out.start()
    copy.get("/events?max_s=15")
    assert time.monotonic() - t0 < 10
    out.join()


def test_old_phone_links_stop_after_linking(app):
    web = browser(app)
    old = app.state.hub.token("s00")
    sign_in(web, link="true")
    assert app.state.hub.host == "s00" and app.state.hub.token("s00") != old and app.state.hub.by_token(old) is None
    app.state.public_url = "https://demo-words.trycloudflare.com"
    assert web.get("/api/qr").status_code == 200 and app.state.hub.by_token(app.state.hub.token("s00")) == "s00"


def test_a_broken_linked_profile_stays_closed(tmp_path, monkeypatch):
    d = tmp_path / "players" / "s00"
    d.mkdir(parents=True)
    (d / "profile.json").write_text('{"id": "s00", "auth": {"google": "1"}, "name": 5}', "utf-8")
    app = make(tmp_path, monkeypatch)
    assert browser(app).get("/insights", headers=HTML).status_code == 403
    hub.shutdown(app)
    name = hub.clean_name("e\u200d\u0301")
    assert hub.clean_name(name) == name


def test_no_room_for_another_player(app, monkeypatch):
    monkeypatch.setattr(hub, "MAX_PROFILES", 1)
    r = sign_in(browser(app))
    assert r.status_code == 409 and i18n.t("login.full") in r.text


def test_phone_socket_without_a_sign_in_is_closed(app):
    from starlette.websockets import WebSocketDisconnect
    mine = browser(app)
    sign_in(mine)
    with pytest.raises(WebSocketDisconnect) as e, browser(app).websocket_connect("/ws/cam", headers={"origin": LOCAL, "host": "localhost:8765"}):
        pass
    assert e.value.code == 1008
