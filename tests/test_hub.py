"""v4 HUB1：多位玩家、每人一個引擎、語言隔離、沒人看就不畫（docs/v4/E14 §1、§2）。"""

import json
import re
import shutil
import threading
import time
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from coach import i18n
from coach.app import engine_service
from coach.app.engine_service import EngineFull, EngineService
from coach.app.session import SetSession
from coach.recording.session_io import load_session
from coach.source.remote import Landmarks
from coach.web import access, hub
from coach.web.app import create_app

GOLD = Path(__file__).parent / "data" / "golden"
TUNNEL = "https://demo-words.trycloudflare.com"
CJK = re.compile("[\u4e00-\u9fff]")
FLAGS = ["features.players=true", "features.standards=true", "features.xp=true", "features.highlights=true",
         "features.phone_camera=true", "features.phone_qr=true"]


def make(tmp_path, monkeypatch, *cli, flags=FLAGS, **kw):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    i18n.set_lang("zh_TW")
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=[*flags, "web.synthetic_seconds=9", *cli], **kw)
    return create_app(svc)


@pytest.fixture
def app(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch)
    yield a
    hub.shutdown(a)
    i18n.set_lang("zh_TW")


@pytest.fixture
def web(app):
    with TestClient(app, base_url="http://127.0.0.1", follow_redirects=False) as c:
        yield c


def drain(q):
    return [q.get_nowait() for _ in range(q.qsize())]


def text_of(events):
    return " ".join(str(v) for e in events for k, v in e.items() if k in ("text", "phase_text", "reasons", "ready", "setup", "tracking_hint", "card", "target"))


# ─────────────── 每一條路由都要分類 ───────────────
def test_every_route_says_who_it_is_for(app):
    from test_defaults_unchanged import routes
    listed = [p for group in access.ROUTES.values() for p in group]
    assert len(listed) == len(set(listed)), "in two groups"
    assert {r.path for r in routes(app)} == set(listed), "add the new page to access.ROUTES"


def test_only_the_phone_pages_answer_from_outside(app):
    k = app.state.phone_token
    with TestClient(app, base_url=TUNNEL, follow_redirects=False) as c:
        for path in access.ROUTES["PLAYER"] | access.ROUTES["LOCAL"]:
            url = re.sub(r"\{[^}]+\}", "x1", path)
            got = {m: c.request(m, url, params={"k": k}).status_code for m in ("GET", "POST")}
            assert got == {"/cam": {"GET": 200, "POST": 405}, "/ws/cam": {"GET": 404, "POST": 404}}.get(path, {"GET": 403, "POST": 403}), path


# ─────────────── 一起跑和單獨跑一樣 ───────────────
def feed(svc, session):
    """把錄檔當成手機送來的骨架。佇列快滿就等，不會掉幀。"""
    c = svc.remote.new_connection()
    svc.remote.hello(c, session.meta_wh)
    for p in session.poses:
        while svc.remote.pending() > 60:
            time.sleep(.002)
        svc.remote.push(c, Landmarks(p.ts, p.kp2d if p.ok else None, p.vis if p.ok else None, p.kp3d if p.ok else None, 118.0))


class Take:
    def __init__(self, name):
        s = load_session(GOLD / name)
        self.poses = list(s.pose_frames())
        self.meta_wh = tuple(self.poses[0].image_wh)


@pytest.fixture(scope="module")
def takes():
    return {"sq_std": Take("syn_squat_lateral_7of10"), "pu_std": Take("syn_pushup_lateral_7of10"), "pl_std": Take("syn_plank_lateral_2breaks")}


def result(s):
    return s["reps_valid"], s["reps_attempted"], (s.get("hold") or {}).get("effective_s"), s["invalid_reasons"]


def test_four_players_at_once_count_the_same_as_alone_and_the_fifth_is_refused(app, takes, monkeypatch):
    h = app.state.hub
    steps, real = Counter(), SetSession.step

    def step(self, *a):
        out = real(self, *a)
        steps[self.cfg.session.subject_id] += 1
        return out

    def finish(svc, card):                                                   # 每一幀都算完才結束
        end = time.monotonic() + 60
        while steps[svc.player] < len(takes[card].poses) and time.monotonic() < end:
            time.sleep(.005)
        assert steps[svc.player] == len(takes[card].poses) and svc.remote.dropped == 0
        steps[svc.player] = 0
        return result(svc.stop())

    monkeypatch.setattr(SetSession, "step", step)
    cards = ["sq_std", "pu_std", "pl_std", "sq_std"]
    alone = {}
    for card in dict.fromkeys(cards):
        svc = h.get(h.first).service
        svc.start(card, source="remote", extra_cli=["session.side_only_squat=true"] if card == "sq_std" else None)
        feed(svc, takes[card])
        alone[card] = finish(svc, card)
    assert alone["sq_std"][:2] == (7, 10) and alone["pu_std"][:2] == (6, 9)      # 伏地挺身的處方確認用掉第 1 下
    ids = [h.first] + [h.players.add(n).id for n in ("Amy", "Bob", "Cat", "Dan")]
    seats = [h.get(p) for p in ids]
    for n, (s, card) in enumerate(zip(seats, cards, strict=False)):
        s.service.set_lang(i18n.LANGS[n % 2])
        s.service.start(card, lang=i18n.LANGS[n % 2], source="remote", extra_cli=["session.side_only_squat=true"] if card == "sq_std" else None)
    with pytest.raises(EngineFull):
        seats[4].service.start("sq_std", source="remote")
    assert not seats[4].service.running and h.training
    ths = [threading.Thread(target=feed, args=(s.service, takes[c])) for s, c in zip(seats, cards, strict=False)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(120)
    for s, card in zip(seats, cards, strict=False):
        got, want = finish(s.service, card), alone[card]
        assert got[:2] + got[3:] == want[:2] + want[3:], card                    # 次數與原因要完全相同
        # 棒式的秒數：每次的時鐘起點不同，浮點誤差會讓「持續 0.6 秒」的邊界早或晚一幀
        assert got[2] == pytest.approx(want[2], abs=.15), card
    assert not h.training


def test_two_languages_at_the_same_time_never_mix(app):
    h = app.state.hub
    a, b = h.get(h.first).service, h.get(h.players.add("Amy").id).service
    b.gate = lambda source: nullcontext()                                             # 這裡用合成來源代替手機
    b.set_lang("en")
    qa, qb = a.subscribe(), b.subscribe()
    a.start("pl_std", lang="zh_TW", source="synthetic")
    b.start("sq_std", lang="en", source="synthetic", extra_cli=["session.side_only_squat=true"])
    assert a.wait(60) and b.wait(60)
    zh, en = text_of(drain(qa)), text_of(drain(qb))
    assert CJK.search(zh) and not CJK.search(en) and len(en) > 200
    assert not re.search(r"\b(hips|knee|lower|squat|camera)\b", zh, re.I)
    assert i18n.get_lang() == "zh_TW"                                        # 整個程式的預設值沒有被改掉
    b.set_lang("zh_TW")
    assert b.own.lang == "zh_TW" and a.own.lang == "zh_TW"


def test_plan_thread_uses_the_language_of_its_player(app):
    from coach.web.plans import Item
    h = app.state.hub
    seat = h.get(h.players.add("Amy").id)
    seat.service.gate = lambda source: nullcontext()
    seat.service.set_lang("en")
    q = seat.service.subscribe()
    assert seat.runner.start("p", "sunday", [Item(card="sq_std", sets=1, target=1, unit="reps", rest_s=0)], "synthetic")
    end = time.monotonic() + 60
    while seat.runner.running and time.monotonic() < end:
        time.sleep(.02)
    seat.runner._join()
    plan = [e for e in drain(q) if e["type"] == "plan"]
    assert plan and not CJK.search(json.dumps(plan, ensure_ascii=False)) and seat.service.summaries
    assert (seat.service.plans_dir / "run.json").is_file() and not (seat.service.data_dir / "plans").exists()


# ─────────────── 玩家 ───────────────
def test_names(web, app):
    h = app.state.hub
    assert web.post("/api/player/new", data={"name": "<b>Eve</b>"}).status_code == 303
    p = h.players.get(h.host)
    assert p.name == "<b>Eve</b>" and "&lt;b&gt;Eve" in web.get("/").text and "<b>Eve" not in web.get("/").text
    for bad in ("", "   ", "\u202e\u200b", "x" * 13):
        assert web.post("/api/player/new", data={"name": bad}).status_code == 422, bad
    assert hub.clean_name("  A\u202e b\t\n c ") == "A b c"
    web.post("/api/player/rename", data={"name": "阿明"})
    again = hub.Players(app.state.service.data_dir, "s00")
    assert again.get(p.id).name == "阿明" and [x.id for x in again.all()] == ["s00", p.id]


def test_unreadable_profiles_are_ignored(tmp_path):
    for folder, text in (("bad", "{"), ("other", json.dumps({"id": "x", "name": "A", "created": ""})),
                         ("long", json.dumps({"id": "long", "name": "x" * 50, "created": ""}))):
        (tmp_path / "players" / folder).mkdir(parents=True)
        (tmp_path / "players" / folder / "profile.json").write_text(text, "utf-8")
    assert [p.id for p in hub.Players(tmp_path, "s00").all()] == ["s00"]


def test_laptop_camera_and_speaker_belong_to_one_player(app, web):
    h = app.state.hub
    h._laptop_audio = True
    web.post("/api/player/new", data={"name": "Amy"})
    amy, first = h.get(h.host), h.get("s00")
    assert h.host != "s00" and amy.service.audio_enabled and not first.service.audio_enabled
    amy.service.audio_enabled = False                                        # 測試不出聲
    with pytest.raises(EngineFull):
        first.service.start("sq_std", source="synthetic")
    amy.service.start("sq_std", source="synthetic", extra_cli=["source.synthetic.seconds=600", "session.side_only_squat=true"])
    assert web.post("/api/player/select", data={"player": "s00"}).status_code == 409 and h.host == amy.player
    assert web.post("/api/player/new", data={"name": "Bob"}).status_code == 409 and len(h.players.all()) == 2
    amy.service.stop()
    assert web.post("/api/player/select", data={"player": "s00"}).status_code == 303 and h.host == "s00"
    assert web.post("/api/player/select", data={"player": "nobody"}).status_code == 404
    first.service.audio_enabled = False


def test_the_chosen_player_is_remembered(tmp_path, monkeypatch, app, web):
    web.post("/api/player/new", data={"name": "Amy"})
    pid = app.state.hub.host
    b = make(tmp_path, monkeypatch)
    assert b.state.hub.host == pid and b.state.hub.get(pid).service.cfg.session.subject_id == pid
    shutil.rmtree(tmp_path / "players" / pid)
    assert make(tmp_path, monkeypatch).state.hub.host == "s00"


def test_idle_engines_are_dropped_but_not_busy_or_watched_ones(app, monkeypatch):
    h = app.state.hub
    a, b, c = (h.players.add(n).id for n in "abc")
    old = {p: h.get(p) for p in (a, b, c)}
    q = old[b].service.subscribe()
    token = h.token(a)
    for s in old.values():
        s.used -= 10_000
    h._sweep()
    assert set(h._seats) == {"s00", b}
    old[b].service.unsubscribe(q)
    assert h.get(a) is not old[a] and h.token(a) == token and h.by_token(token) == a


def test_others_can_be_chosen_while_somebody_trains_with_a_phone(app, web, takes):
    h = app.state.hub
    first = h.get("s00").service
    first.start("sq_std", source="remote")
    amy = h.players.add("Amy").id
    assert web.post("/api/player/select", data={"player": amy}).status_code == 303 and h.host == amy
    assert first.running and first.muted and not h.get(amy).service.muted      # 喇叭換人用
    h.get(amy).service.start("sq_std", source="synthetic")
    first.stop()


def test_switching_waits_until_a_start_is_complete(app, monkeypatch):
    h = app.state.hub
    amy, first, order = h.players.add("Amy").id, h.get("s00").service, []
    inside, real = threading.Event(), engine_service.load_config

    def slow(*a, **kw):
        inside.set()
        time.sleep(.3)
        order.append("config")
        return real(*a, **kw)

    monkeypatch.setattr(engine_service, "load_config", slow)
    th = threading.Thread(target=lambda: first.start("sq_std", source="synthetic", extra_cli=["source.synthetic.seconds=600"]))
    th.start()
    inside.wait(5)
    assert h.switch(amy) is False and order == ["config"] and h.host == "s00"
    th.join()


def test_a_plan_pauses_instead_of_waiting_for_the_camera(app):
    from coach.web.plans import Item
    seat = app.state.hub.get(app.state.hub.players.add("Amy").id)
    seat.runner.start("p", "sunday", [Item(card="sq_std", sets=1, target=1, unit="reps", rest_s=0)], "synthetic")
    seat.runner._join()
    assert seat.runner.run.phase == "paused" and seat.runner.snapshot()["note"] == i18n.t("player.full")


def test_language_is_remembered(app, web, tmp_path, monkeypatch):
    web.post("/api/player/new", data={"name": "Amy"})
    web.post("/api/lang", data={"lang": "en"})
    pid = app.state.hub.host
    assert "Workout planner" in web.get("/").text
    assert make(tmp_path, monkeypatch).state.hub.get(pid).service.own.lang == "en"


# ─────────────── 誰看得到什麼 ───────────────
@pytest.fixture
def two(app, web, tmp_path):
    """s00 有一份錄檔；Amy 也有一份，現在的玩家是 Amy。"""
    web.post("/api/player/new", data={"name": "Amy"})
    amy = app.state.hub.host
    for name, who in (("20260101_a", "s00"), ("20260102_b", amy)):
        d = tmp_path / "sessions" / name
        shutil.copytree(GOLD / "syn_squat_lateral_7of10", d)
        m = json.loads((d / "meta.json").read_text("utf-8"))
        m["session"] |= {"subject_id": who, "variation": "sq_std"}
        m["summary"] = {"reps_valid": 7, "reps_attempted": 10, "variation": "sq_std", "exercise": "squat", "invalid_reasons": {}, "detections": {}, "source": "camera"} | (m.get("summary") or {})
        (d / "meta.json").write_text(json.dumps(m), "utf-8")
    return amy


def test_a_player_never_sees_the_recordings_of_another(app, web, two):
    mine, other = "20260102_b", "20260101_a"
    def look(sid):
        return {p: web.get(p.format(sid)).status_code for p in ("/review/{}", "/api/review/{}", "/api/insights/{}", "/api/review/{}/video.webm")}
    assert set(look(other).values()) == {404}, look(other)
    assert not {404, 403} & set(look(mine).values()), look(mine)
    assert "7" in web.get(f"/summary/{mine}").text and "sq_std" not in web.get(f"/summary/{other}").text
    for page in ("/", "/insights"):
        t = web.get(page).text
        assert mine in t and other not in t, page
    assert web.post("/api/replay", data={"session": other}).status_code == 404
    r = web.post(f"/api/coach-analysis/{other}", headers={"x-coach-review": "1", "x-coach-preview": "1"})
    assert r.status_code == 404
    web.post("/api/player/select", data={"player": "s00"})
    assert other in web.get("/insights").text and mine not in web.get("/insights").text


def test_a_phone_token_only_opens_the_camera_of_its_player(app, two):
    h = app.state.hub
    ta, t0 = h.token(two), app.state.phone_token
    assert ta != t0
    with TestClient(app, base_url=TUNNEL, follow_redirects=False) as c:
        assert c.get(f"/cam?k={ta}").status_code == 200 and c.get("/cam?k=nope").status_code == 403
        for p in ("/", "/insights", "/summary/20260102_b", "/review/20260102_b", "/api/review/20260102_b", "/events", "/api/status"):
            assert c.get(p, params={"k": ta}).status_code == 403
        ws = TUNNEL.replace("https", "wss") + "/ws/cam"
        with c.websocket_connect(f"{ws}?k={ta}", headers={"Origin": TUNNEL}) as s:
            s.send_json({"t": "hello", "w": 640, "h": 480})
            s.send_json({"t": "ping", "c0": 1})
            s.receive_json()
            assert h.get(two).service.remote.size == (640, 480) and h.get("s00").service.remote.size is None
        with pytest.raises(WebSocketDisconnect), c.websocket_connect(f"{ws}?k=bad", headers={"Origin": TUNNEL}) as s:
            s.receive_json()


def test_qr_belongs_to_the_chosen_player(app, web, two):
    from test_phone_link import read_qr
    web.post("/api/phone", json={"url": TUNNEL})
    assert read_qr(web.get("/api/qr").content).endswith("k=" + app.state.hub.token(two))


def test_progress_is_separate(app, two):
    h = app.state.hub
    h.get(two).service.progress.ensure("sq_std", "reps", 9)
    assert h.get("s00").service.progress.standard("sq_std") is None
    assert (app.state.service.data_dir / "players" / two / "progress.json").is_file()


def test_ai_waits_for_every_player(app, web, two, monkeypatch):
    first = app.state.hub.get("s00").service
    monkeypatch.setattr(type(first), "running", property(lambda self: self is first))
    r = web.post("/api/coach-analysis/20260102_b", headers={"x-coach-review": "1"})
    assert r.status_code == 409 and app.state.reviews.busy()


# ─────────────── 沒有人看就不畫 ───────────────
def test_preview_is_only_drawn_while_somebody_watches(tmp_path, monkeypatch):
    drawn = []
    real = EngineService._draw
    monkeypatch.setattr(EngineService, "_draw", lambda self, *a: drawn.append(1) or real(self, *a))
    out = {}
    for lazy in ("false", "true"):
        monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path / lazy))
        svc = EngineService(profile="synthetic", audio=False, realtime=False,
                            cli=[f"features.lazy_preview={lazy}", "web.synthetic_seconds=9", "web.mjpeg_fps=30"])
        drawn.clear()
        svc.start("sq_std", source="synthetic", extra_cli=["session.side_only_squat=true"])
        out[lazy] = result(svc.wait(60)), len(drawn)
        if lazy == "true":
            svc.watch(1)
            svc.start("sq_std", source="synthetic", extra_cli=["session.side_only_squat=true"])
            assert result(svc.wait(60)) == out[lazy][0] and drawn and svc.latest_jpeg()[1]
    assert out["false"][1] > 0 and out["true"][1] == 0 and out["false"][0] == out["true"][0]


def test_stream_counts_its_viewers(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False)
    seen = []
    monkeypatch.setattr(svc, "latest_jpeg", lambda: (seen.append(svc._viewers) or len(seen), b"x"))
    with TestClient(create_app(svc), base_url="http://127.0.0.1") as c:
        c.get("/stream.mjpg?max_frames=2")
    assert seen == [1, 1] and svc._viewers == 0


def test_single_user_is_untouched(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, flags=[])
    s = a.state.service
    assert a.state.hub is None and s.player is None and s.own is None and s.plans_dir == s.data_dir / "plans"
    assert s.owns({"session": {"subject_id": "anyone"}}) and s.owns({})
    assert engine_service.EngineFull.__mro__[1] is engine_service.EngineBusy
    assert np.isfinite(s.cfg.rooms.idle_s)
