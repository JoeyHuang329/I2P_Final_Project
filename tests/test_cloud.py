"""v4 DP1：雲端模式（docs/v4/E15 §4）。沒有本機管理者，每個人只看得到自己的資料。"""

import json
import shutil
import subprocess
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.core.config import load_config
from coach.core.paths import REPO_ROOT
from coach.web import access, auth, hub
from coach.web.app import create_app
from coach.web.cloud import Limit

URL = "https://spp-coach-123.asia-east1.run.app"
CID = "1234567890-abc.apps.googleusercontent.com"
HTML = {"accept": "text/html"}


def make(tmp_path, monkeypatch, *cli, cid=""):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("COACH_GOOGLE_CLIENT_ID", cid)
    a = create_app(EngineService(profile="cloud", audio=False, cli=list(cli)))
    a.state.auth.verify = lambda token, audience: json.loads(token)
    return a


@pytest.fixture
def app(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch)
    yield a
    hub.shutdown(a)


def browser(app, base=URL, **headers):
    return TestClient(app, base_url=base, follow_redirects=False, headers=headers)


def guest(app, **headers):
    web = browser(app, **headers)
    assert web.post("/auth/guest", data={"agree": "true"}).headers["location"] == "/"
    return web


def player_of(app, web):
    return app.state.auth._all[auth.Auth._key(web.cookies[auth.COOKIE])]["player"]


# ─────────────── 沒登入 ───────────────
def paths(kind):
    return [p.replace("{ex}", "squat").replace("{vid}", "sq_std").replace("{sid}", "x").replace("{idx}", "0") for p in access.ROUTES[kind]]


@pytest.mark.parametrize("base", [URL, "http://127.0.0.1:8799", "http://localhost"])
def test_strangers_see_nothing(app, base):
    web = browser(app, base)
    r = web.get("/", headers=HTML)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    for p in paths("PLAYER"):
        assert web.get(p).status_code in (403, 405), p
        assert web.post(p, data={}).status_code in (403, 405), p
    for p in paths("LOCAL"):
        if p not in access.CLOUD_EXTRA:
            assert web.get(p).status_code == 403 and web.post(p, data={}).status_code == 403, p
    assert web.get("/api/alive").json() == {"ok": True}
    assert "s00" not in web.get("/login").text


def test_every_cloud_route_is_a_known_route():
    known = set().union(*access.ROUTES.values())
    assert known >= access.CLOUD_NEVER and known >= access.CLOUD_EXTRA
    ok = [p for p in ("/api/replay", "/api/calibrate", "/api/skip-setup", "/health", "/rooms", "/api/ai-setup", "/openapi.json", "/api/player/select", "/api/phone",
                      "/join/ABCD", "/login/x", "/x/login") if access.allowed(p, {"host": "localhost"}, "t", "t", True, True, True, cloud=True)]
    assert ok == []
    assert not access.allowed("/cam", {"host": "localhost"}, "right", "wrong", True, cloud=True)


# ─────────────── 訪客 ───────────────
def test_guests_agree_first_and_are_separate(app):
    web = browser(app)
    r = web.post("/auth/guest")
    assert r.status_code == 400 and auth.COOKIE not in web.cookies and len(app.state.hub.players.all()) == 1
    a, b = guest(app), guest(app)
    pa, pb = player_of(app, a), player_of(app, b)
    assert pa != pb and app.state.hub.players.get(pa).guest and app.state.hub.players.get(pa).agreed
    a.post("/api/player/rename", data={"name": "Ann"})
    assert app.state.hub.players.name(pa) == "Ann" and app.state.hub.players.name(pb) != "Ann"
    assert "Ann" in a.get("/").text and "Ann" not in b.get("/").text
    assert app.state.hub.token(pa) in a.get("/my-camera").headers["location"] and app.state.hub.token(pa) != app.state.hub.token(pb)


def test_pages_work_and_have_no_laptop_controls(app):
    web = guest(app)
    for p in ("/", "/exercise/squat", "/variation/sq_std", "/planner", "/insights", "/coach-chat", "/login"):
        r = web.get(p)
        assert r.status_code == 200, p
        for word in ('value="camera"', 'value="synthetic"', "/api/calibrate", "ai-setup", "tunnel.ps1", "/api/player/select", "/rooms"):
            assert word not in r.text, (p, word)
        assert r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"
    assert "/api/start?here=1" in web.get("/variation/sq_std").text
    assert web.get("/api/qr").headers["content-type"] == "image/png"


def test_only_the_own_camera(app):
    web = guest(app)
    for source in ("camera", "synthetic"):
        assert web.post("/api/start", data={"variation": "sq_std", "source": source}).status_code == 400
        assert web.post("/api/plan/start", data={"weekday": "mon", "source": source}).status_code == 400
        assert web.post("/api/chat/start", data={"source": source}).status_code == 400
    r = web.post("/api/start?here=1", data={"variation": "sq_std", "source": "remote"})
    assert r.headers["location"] == "/my-camera"
    svc = app.state.hub.get(player_of(app, web)).service
    assert svc.running and svc.status()["source"] == "remote"
    page = web.get(web.get("/my-camera").headers["location"])
    assert page.status_code == 200 and "/static/cam.js" in page.text
    svc.stop()
    done = web.get(f"/summary/{svc.current_id}").text
    assert "if(await show(true) && false) await show(false);" in done and "Gemma" not in done


def test_full(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, "rooms.max_players=1")
    one, two = guest(a), guest(a)
    one.post("/api/start", data={"variation": "sq_std", "source": "remote"})
    r = two.post("/api/start", data={"variation": "sq_std", "source": "remote"})
    assert r.status_code == 409 and r.json()["detail"] == i18n.t("cloud.full")
    hub.shutdown(a)


def test_language_before_and_after_signing_in(app):
    assert "I understand" in browser(app, **{"accept-language": "en-US,en"}).get("/login").text
    assert "我了解" in browser(app, **{"accept-language": "zh-TW"}).get("/login").text
    web = browser(app, **{"accept-language": "zh-TW"})
    web.post("/auth/guest?lang=en", data={"agree": "true"})
    assert "Start with this device" in web.get("/variation/sq_std").text


# ─────────────── Google ───────────────
def google(web, sub="1", name="Ann", **form):
    web.get("/login")
    csrf = web.cookies[auth.CSRF]
    return web.post("/auth/google", data={"credential": json.dumps({"sub": sub, "name": name, "nonce": csrf}), "csrf": csrf} | form)


def test_google(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, cid=CID)
    one = browser(a)
    assert google(one).status_code == 400 and auth.COOKIE not in one.cookies           # 還沒同意
    r = google(one, agree="true")
    assert r.status_code == 303 and "Secure" in r.headers["set-cookie"]
    two = guest(a)
    p = player_of(a, two)
    google(two, sub="2", name="Bob", agree="true", link="true")                       # 訪客把紀錄帶過去
    assert player_of(a, two) == p and a.state.hub.players.get(p).auth == {"google": "2"} and not a.state.hub.players.get(p).guest
    three = guest(a)
    google(three, sub="1", agree="true", link="true")                                 # 已經有帳號：回到原本那位
    assert player_of(a, three) == player_of(a, one) and "Ann" in three.get("/").text
    hub.shutdown(a)


def test_secure_cookie_behind_the_platform(app):
    web = browser(app, "http://spp-coach.run.app", **{"x-forwarded-proto": "https"})
    assert "Secure" in web.post("/auth/guest", data={"agree": "true"}).headers["set-cookie"]


# ─────────────── 刪除 ───────────────
def leave_data(root, player, name):
    d = root / "sessions" / name
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"session": {"subject_id": player}}), "utf-8")
    (root / "reviews" / name).mkdir(parents=True)
    return d


def test_delete_my_data(app, tmp_path):
    a, b = guest(app), guest(app)
    pa, pb = player_of(app, a), player_of(app, b)
    mine, other = leave_data(tmp_path, pa, "one"), leave_data(tmp_path, pb, "two")
    broken = tmp_path / "sessions" / f"2026_{pa}_squat_side"
    broken.mkdir()
    a.post("/api/start", data={"variation": "sq_std", "source": "remote"})
    assert a.post("/auth/delete").status_code == 400 and mine.exists()
    cookie = a.cookies[auth.COOKIE]
    assert a.post("/auth/delete", data={"sure": "true"}).headers["location"] == "/login"
    assert not mine.exists() and not broken.exists() and not (tmp_path / "reviews" / "one").exists() and not (tmp_path / "players" / pa).exists()
    assert other.exists() and (tmp_path / "reviews" / "two").exists() and (tmp_path / "players" / pb).exists()
    late = browser(app)
    late.cookies.set(auth.COOKIE, cookie)
    assert late.get("/api/status").status_code == 403 and b.get("/api/status").status_code == 200
    assert not app.state.hub.forget("s00") and not app.state.hub.forget("../x")


def test_old_guests_are_deleted(app, tmp_path):
    web, new = guest(app), guest(app)
    old = player_of(app, web)
    d = leave_data(tmp_path, old, "old")
    app.state.hub.players.change(old, created=(datetime.now().astimezone() - timedelta(hours=25)).isoformat())
    assert app.state.hub.forget_old_guests() == 1 and not d.exists() and old not in app.state.hub.players
    assert web.get("/", headers=HTML).status_code == 303 and new.get("/").status_code == 200


def test_links_are_not_followed_when_deleting(tmp_path):
    root, keep = tmp_path / "sessions", tmp_path / "keep"
    root.mkdir()
    keep.mkdir()
    hub._remove(keep, root)
    hub._remove(root, root)
    assert keep.exists() and root.exists()


# ─────────────── 防濫用 ───────────────
def test_limits(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, "cloud.logins_per_minute=3")
    codes = [browser(a, **{"x-forwarded-for": f"9.9.9.{n}, 1.1.1.1"}).post("/auth/guest", data={"agree": "true"}).status_code for n in range(5)]
    assert codes == [303, 303, 303, 429, 429]                                         # 自己寫的位址不算
    assert browser(a, **{"x-forwarded-for": "2.2.2.2"}).post("/auth/guest", data={"agree": "true"}).status_code == 303
    web = guest(a, **{"x-forwarded-for": "3.3.3.3"})
    assert web.post("/api/chat/say", data={"text": "x" * 300_000}).status_code == 413
    assert web.post("/api/chat/say", content=iter([b"text=hi"]), headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 413
    hub.shutdown(a)
    now = [0.0]
    m = Limit(1, lambda: now[0])
    assert m.ok("a") and not m.ok("a") and m.ok("b")
    now[0] = 61
    assert m.ok("a")


def test_cross_site(app):
    web = guest(app)
    assert web.get("/", headers=HTML | {"sec-fetch-site": "cross-site"}).status_code == 200                 # 從聊天軟體點開
    assert web.get("/api/status", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert web.post("/auth/delete", data={"sure": "true"}, headers={"origin": "https://evil.example"}).status_code == 403


# ─────────────── 設定與部署檔 ───────────────
@pytest.mark.parametrize("bad", ["features.rooms=true", "features.highlights=true", "features.admin_skip=true",
                                 "features.phone_camera=false features.phone_qr=false features.phone_voice=false"])
def test_unsafe_mixes_are_refused(bad):
    with pytest.raises(ValueError, match="cloud.enabled"):
        load_config(profile="cloud", cli=bad.split())


def test_cloud_is_off_everywhere_else():
    for f in (REPO_ROOT / "config" / "profiles").glob("*.yaml"):
        assert load_config(profile=f.stem).cloud.enabled == (f.stem == "cloud"), f.stem


def test_upload_list(tmp_path):
    """用 git 自己的規則檢查 .gcloudignore：兩者語法相同。"""
    git = shutil.which("git")
    subprocess.run([git, "init", "-q", str(tmp_path)], check=True)
    shutil.copy(REPO_ROOT / ".gcloudignore", tmp_path / ".gitignore")
    sent = ["Dockerfile", "pyproject.toml", "uv.lock", "README.md", "src/coach/web/app.py", "src/coach/web/static/vendor/mediapipe/wasm/vision_wasm_internal.wasm",
            "models/pose_landmarker_full.task", "models/pose_landmarker_lite.task", "data/cache/audio/zh_TW/cue_go.wav", "config/profiles/cloud.yaml", "i18n/en.yaml"]
    kept = ["data/sessions/a/meta.json", "data/players/p1/profile.json", "data/reviews/a/player.json", "data/auth/sessions.json", "data/plans/run.json", "data/calib/last_standing.json",
            ".env", ".env.local", "docs/temp.txt", "docs/v4/night_log.md", "tests/test_cloud.py", "config/users/me.yaml", "my-serviceaccount-1.json", "src/key.pem",
            "models/other.task", ".git/config", "data/cache/x.json", "CLAUDE.md", "tools/tunnel.ps1", "new_secret.txt"]
    for p in sent + kept:
        r = subprocess.run([git, "-C", str(tmp_path), "check-ignore", "-q", "--no-index", p])
        assert (r.returncode == 0) == (p in kept), p


def test_dockerfile_copies_only_what_is_uploaded():
    text = (REPO_ROOT / "Dockerfile").read_text("utf-8")
    assert "USER coach" in text and "--profile\", \"cloud\"" in text and "ollama" not in text.lower()
    lock = (REPO_ROOT / ".gcloudignore").read_text("utf-8")
    for line in text.splitlines():
        if line.startswith("COPY ") and "--from" not in line:
            for f in line.split()[1:-1]:
                assert f"!/{f.split('/')[0]}" in lock, f


def test_deploy_script():
    raw = (REPO_ROOT / "tools" / "deploy_cloud.ps1").read_bytes()
    text = raw.decode("utf-8-sig")
    assert raw.startswith(b"\xef\xbb\xbf") and '-cne "yes"' in text and "10001" in text and "--uid 10001" in (REPO_ROOT / "Dockerfile").read_text("utf-8")
    for flag in ('"--min-instances", "1"', '"--max-instances", "1"', '"--timeout", "3600"', '"--no-cpu-throttling"', '"--allow-unauthenticated"'):
        assert flag in text


def test_deploy_script_only_shows(tmp_path):
    """-Show 不需要 gcloud，也不執行任何東西。Windows PowerShell 5.1 與 pwsh 都能讀這個檔案。"""
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("no PowerShell on this machine")
    t0 = time.monotonic()
    r = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(REPO_ROOT / "tools" / "deploy_cloud.ps1"), "-Project", "demo-project", "-Show"],
                       capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    out = r.stdout.decode("utf-8", "replace")
    assert r.returncode == 0 and "run deploy spp-coach" in out and "demo-project-coach-data" in out and time.monotonic() - t0 < 60, out


# ─────────────── 審查找到的問題 ───────────────
def test_abandoned_sets_give_their_place_back(app):
    web = guest(app)
    web.post("/api/start", data={"variation": "sq_std", "source": "remote"})
    svc = app.state.hub.get(player_of(app, web)).service
    until = time.monotonic() + 10                                                     # 引擎啟動時編號會從暫時的換成錄檔名稱，等它換好
    while svc._status.get("state") != "running" and time.monotonic() < until:
        time.sleep(.01)
    assert app.state.hub.stop_abandoned() == 0 and svc.running
    k = (player_of(app, web), svc.current_id)
    app.state.hub._since[k] -= 200                                                    # 200 秒前開始
    svc.remote.heard = time.monotonic()                                               # 手機還在送
    assert app.state.hub.stop_abandoned() == 0
    svc.remote.heard = app.state.hub._since[k]                                        # 之後就沒有消息。不能寫 0：剛開機的 CI，monotonic 還不到 180
    assert app.state.hub.stop_abandoned() == 1
    svc.wait(10)
    assert not svc.running


def test_camera_link_still_works_after_linking_google(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, cid=CID)
    web = guest(a)
    old = web.get("/my-camera").headers["location"]
    google(web, sub="5", agree="true", link="true")
    new = web.get("/my-camera").headers["location"]
    assert new != old and web.get(new).status_code == 200 and browser(a).get(old).status_code == 403
    hub.shutdown(a)


def test_expired_guests_go_even_while_training(app):
    web = guest(app)
    p = player_of(app, web)
    web.post("/api/start", data={"variation": "sq_std", "source": "remote"})
    app.state.hub.players.change(p, created=hub.LONG_AGO)
    assert app.state.hub.forget_old_guests() == 1 and p not in app.state.hub.players and not app.state.hub.training
    q = player_of(app, guest(app))
    app.state.hub.players.change(q, guest=False, auth={"google": "9"})                # 清理的同時連結了 Google
    assert not app.state.hub.forget(q, only_guest=True) and q in app.state.hub.players


def test_files_that_could_not_be_deleted_are_tried_again(app, tmp_path, monkeypatch):
    p = player_of(app, guest(app))
    d = leave_data(tmp_path, p, "locked")
    with monkeypatch.context() as m:
        m.setattr(hub.shutil, "rmtree", lambda *a: (_ for _ in ()).throw(OSError("busy")))
        assert app.state.hub.forget(p)
    assert d.exists()
    saved = json.loads((tmp_path / "players" / p / "profile.json").read_text("utf-8"))
    assert saved["guest"] and saved["created"] == hub.LONG_AGO and saved["auth"] is None       # 重開後也會再刪
    app.state.hub._delete_again()
    assert not d.exists() and not (tmp_path / "players" / p).exists()
    (tmp_path / "players" / p).mkdir()                                                # 還在路上的請求又寫了檔案
    app.state.hub._delete_again()
    assert not (tmp_path / "players" / p).exists() and not app.state.hub._gone


def test_review_does_not_wait_for_other_visitors(app, tmp_path):
    one, two = guest(app), guest(app)
    p = player_of(app, one)
    d = tmp_path / "sessions" / "set1"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({
        "schema_ver": 1, "status": "complete", "session": {"subject_id": p, "exercise": "squat", "variation": "sq_std"}, "config_snapshot": {"source": {"kind": "remote"}},
        "summary": {"source": "remote", "exercise": "squat", "variation": "sq_std", "reps_valid": 3, "reps_attempted": 4, "invalid_reasons": {"HALF_REP": 1},
                    "reps": [{"index": n, "valid": n < 3, "reasons": [] if n < 3 else ["HALF_REP"], "t_start": n, "t_end": n + 1} for n in range(4)]}}), "utf-8")
    two.post("/api/start", data={"variation": "sq_std", "source": "remote"})
    r = one.post("/api/coach-analysis/set1", headers={"x-coach-review": "1"})
    assert r.status_code == 200 and r.json()["mode"] == i18n.t("cloud.review_mode") and r.json()["facts"]
    assert two.post("/api/coach-analysis/set1", headers={"x-coach-review": "1"}).status_code == 404


def test_guests_per_day(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, "cloud.guests_per_day=2")
    assert [browser(a).post("/auth/guest", data={"agree": "true"}).status_code for _ in range(3)] == [303, 303, 429]
    hub.shutdown(a)
