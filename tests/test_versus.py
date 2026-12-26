"""v4 RM2、PA1：同時對戰與手機出聲（docs/v4/E14 §5）。"""

import json
import threading
import time
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from test_hub import Take, result
from test_rooms import FAST, FLAGS, TUNNEL, act, app, make, phone, room, until, web  # noqa: F401

from coach import i18n
from coach.app.session import SetSession
from coach.core.config import load_config
from coach.source.remote import Landmarks
from coach.web import access, hub
from coach.web.hub import Players

VERSUS = "features.versus=true"
SIDE = ["session.side_only_squat=true"]


@pytest.fixture(scope="module")
def squat():
    return Take("syn_squat_lateral_7of10")


@pytest.fixture
def app(tmp_path, monkeypatch):  # noqa: F811
    a = make(tmp_path, monkeypatch, VERSUS, "rooms.time_s=30")
    yield a
    hub.shutdown(a)
    i18n.set_lang("zh_TW")


@pytest.fixture
def steps(monkeypatch):
    n, real = Counter(), SetSession.step

    def step(self, *a):
        out = real(self, *a)
        n[self.cfg.session.subject_id] += 1
        return out

    monkeypatch.setattr(SetSession, "step", step)
    return n


def versus(app, web, names=("Amy", "Bob"), mode="pvp_time", connect=True, **form):  # noqa: F811
    r, ids = room(app, web, mode, names, source="remote", style="together", **form)
    for p in ids if connect else ():
        app.state.hub.get(p).service.watch(1)                                      # 手機連著
    return r, ids


class Phone:
    """一支手機。時間由測試決定：dt 是這支手機的時鐘和別人差多少，結果不應該受影響。"""

    def __init__(self, svc, take, dt=0.0):
        self.svc, self.take, self.dt, self.n = svc, take, dt, 0
        self.conn = svc.remote.new_connection()
        svc.remote.hello(self.conn, take.meta_wh)

    def send(self, upto=None):
        for p in self.take.poses[self.n:upto]:
            while self.svc.remote.pending() > 60 and self.svc.running:
                time.sleep(.002)
            ok = p.ok
            self.svc.remote.push(self.conn, Landmarks(p.ts + self.dt, p.kp2d if ok else None, p.vis if ok else None, p.kp3d if ok else None, 118.0))
            self.n += 1


def together(phones, upto=None):
    ths = [threading.Thread(target=p.send, args=(upto,)) for p in phones]
    for t in ths:
        t.start()
    for t in ths:
        t.join(60)


def svc_of(app, p):  # noqa: F811
    return app.state.hub.get(p).service


# ─────────────── 計數與單獨跑相同 ───────────────
def test_four_players_count_the_same_as_alone_and_only_after_the_common_start(app, web, squat, steps):  # noqa: F811
    first = svc_of(app, "s00")
    first.cfg.rooms.time_s = 600                          # 時間到的保護看真實時間；電腦很忙時四個引擎可能超過 30 秒，這一題要比的是計數
    first.start("sq_std", source="remote", extra_cli=SIDE)
    Phone(first, squat).send()
    until(lambda: steps["s00"] == len(squat.poses))
    alone = first.stop()
    r, ids = versus(app, web, ("Amy", "Bob", "Cat", "Dan"))
    act(web, r, "begin")
    assert r.room.phase == "gather" and sum(svc_of(app, p).running for p in ids) == 4
    phones = [Phone(svc_of(app, p), squat, dt=1000.0 * n) for n, p in enumerate(ids)]
    together(phones)
    until(lambda: all(steps[p] == len(squat.poses) for p in ids) or r.room.phase == "done")
    starts = {p: leg.go_at for p, leg in r.legs.items()}
    act(web, r, "stop")
    until(lambda: r.room.phase == "done")
    for p in ids:
        svc = svc_of(app, p)
        summ = svc.summaries[svc.current_id]
        assert svc.remote.dropped == 0 and result(summ) == result(alone)           # 引擎的計數完全相同
        m, reps = r.room.match.scores[p], summ["reps"]
        assert m.valid > 0 and m.attempted < len(reps)                              # 倒數完之前的不算
        if starts:
            assert starts[p] == m.t0 and m.t0 == r.room.match.scores[ids[0]].t0     # 大家同一個時刻開始


def test_nobody_starts_before_everybody_is_ready(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web)
    act(web, r, "begin")
    a, b = (Phone(svc_of(app, p), squat) for p in ids)
    a.send(300)
    until(lambda: r.legs[ids[0]].ready and steps[ids[0]] == 300)
    assert r.room.phase == "gather" and r.go_at is None and r.room.match.scores[ids[0]].t0 is None
    v = {m["player"]: m for m in r.view()["members"]}
    assert v[ids[0]]["ready"] and not v[ids[1]]["ready"] and v[ids[1]]["connected"]
    assert r.event(ids[0])["text"] == i18n.t("room.phone.waiting") and r.event(ids[1])["text"] == i18n.t("room.phone.setup")
    b.send(300)
    until(lambda: r.room.phase == "live")
    assert r.go_at >= max(leg.now for leg in r.legs.values()) and web.get(f"/room/{r.room.code}").status_code == 200
    act(web, r, "stop")
    until(lambda: r.room.phase == "done")


def test_host_can_start_without_the_slow_one_or_remove_them(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web, ("Amy", "Bob", "Cat"))
    act(web, r, "begin")
    assert i18n.t("room.err.nobody_ready") in act(web, r, "start", 409).text
    Phone(svc_of(app, ids[0]), squat).send(300)
    until(lambda: r.legs[ids[0]].ready)
    assert web.post(f"/api/room/{r.room.code}/member", data={"player": ids[2], "what": "leave"}).status_code == 303
    until(lambda: not svc_of(app, ids[2]).running)
    assert r.room.phase == "gather"
    act(web, r, "start")
    assert r.room.phase == "live" and r._live.scores[ids[2]].end == "left"
    act(web, r, "stop")
    until(lambda: r.room.phase == "done")
    assert ids[2] not in r.view()["winners"]


def test_stopping_while_one_waits_cancels_the_match(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web)
    act(web, r, "begin")
    a = Phone(svc_of(app, ids[0]), squat)
    a.send(300)
    until(lambda: r.legs[ids[0]].ready)
    act(web, r, "stop")
    a.send(400)
    until(lambda: r.room.phase != "gather")
    assert r.room.phase == "lobby" and r.go_at is None


def test_somebody_never_ready_does_not_hold_up_endurance(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web, mode="pvp_endurance")
    r.cfg.rooms.wait_setup_s, r.cfg.rooms.countdown_s, r.cfg.rooms.lost_s = .5, 0, 1
    act(web, r, "begin")
    Phone(svc_of(app, ids[0]), squat).send(300)
    until(lambda: r.legs[ids[0]].ready)
    r.legs[ids[0]].now -= 100                                                        # 斷線前的舊時間
    before = time.perf_counter()
    act(web, r, "start")
    assert r.go_at >= before
    until(lambda: r.room.phase == "done", 20)
    assert r.room.match.scores[ids[1]].end == "idle"


def test_xp_trouble_does_not_keep_the_match_open(app, web, monkeypatch):  # noqa: F811
    from coach.web import rooms
    r, ids = versus(app, web)
    act(web, r, "begin")
    monkeypatch.setattr(rooms, "REAL", ("remote",))
    r._live.scores[ids[0]].valid = 3
    monkeypatch.setattr(svc_of(app, ids[0]).xp, "add_versus", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    r.go_at = r._go_wall = time.perf_counter()
    r.room.phase = "live"
    act(web, r, "stop")
    until(lambda: r.room.phase == "done")


def test_everybody_leaving_goes_back_to_the_lobby(app, web):  # noqa: F811
    r, ids = versus(app, web)
    act(web, r, "begin")
    act(web, r, "stop")
    until(lambda: r.room.phase == "lobby")
    assert r.room.match is None and not any(svc_of(app, p).running for p in ids)
    act(web, r, "begin")                                                             # 可以再開始
    act(web, r, "stop")
    until(lambda: r.room.phase == "lobby")


# ─────────────── 斷線 ───────────────
def test_disconnected_in_a_time_trial_the_clock_goes_on(app, web, squat):  # noqa: F811
    r, ids = versus(app, web)
    r.cfg.rooms.time_s, r.cfg.rooms.countdown_s = 2, 0
    act(web, r, "begin")
    together([Phone(svc_of(app, p), squat) for p in ids], 200)                       # 之後兩支手機都斷線
    until(lambda: r.room.phase == "done", 20)
    assert {s.end for s in r.room.match.scores.values()} == {"time"}


def test_disconnected_in_endurance_ends_only_that_player(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web, mode="pvp_endurance")
    r.cfg.rooms.lost_s, r.cfg.rooms.countdown_s = 1.0, 0
    act(web, r, "begin")
    a, b = (Phone(svc_of(app, p), squat) for p in ids)
    together([a, b], 700)
    until(lambda: steps[ids[0]] >= 700 and steps[ids[1]] >= 700)
    had = r._live.scores[ids[0]].valid
    assert had > 0
    until(lambda: a.n == 700 and (b.send(b.n + 5) or r._live.scores[ids[0]].end is not None), 10)
    assert r._live.scores[ids[0]].end == "lost" and r._live.scores[ids[0]].valid == had
    assert r._live.scores[ids[1]].end is None and svc_of(app, ids[1]).running
    act(web, r, "stop")
    until(lambda: r.room.phase == "done")


def test_reconnecting_keeps_the_score(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web, mode="pvp_endurance")
    r.cfg.rooms.countdown_s = 0
    act(web, r, "begin")
    a, b = (Phone(svc_of(app, p), squat) for p in ids)
    together([a, b], 700)
    until(lambda: steps[ids[0]] >= 700)
    had = r._live.scores[ids[0]].valid
    again = Phone(svc_of(app, ids[0]), squat, dt=50.0)                               # 手機重新連線，時鐘重新對
    again.n = 700
    again.send()
    until(lambda: r._live is None or r._live.scores[ids[0]].valid > had or r._live.scores[ids[0]].end)
    act(web, r, "stop")
    until(lambda: r.room.phase == "done")
    assert r.room.match.scores[ids[0]].valid > had > 0


def test_restart_goes_back_to_the_lobby(app, web, tmp_path, monkeypatch):  # noqa: F811
    r, ids = versus(app, web)
    act(web, r, "begin")
    hub.shutdown(app)
    b = make(tmp_path, monkeypatch, VERSUS)
    again = b.state.rooms.get(r.room.code)
    assert again.room.phase == "lobby" and again.room.match is None and [m.player for m in again.room.members] == ids
    hub.shutdown(b)


# ─────────────── 規則與資料隔離 ───────────────
def test_wrong_use(app, web, tmp_path, monkeypatch):  # noqa: F811
    r, ids = versus(app, web, connect=False)
    assert i18n.t("room.err.no_phone") in act(web, r, "begin", 409).text
    for p in ids:
        svc_of(app, p).watch(1)
        web.post(f"/api/room/{r.room.code}/member", data={"player": p, "source": "camera"})
    assert i18n.t("room.err.one_camera") in act(web, r, "begin", 409).text
    five, _ = versus(app, web, tuple("ABCDE"))
    assert i18n.t("room.err.too_many") in act(web, five, "begin", 409).text
    b = make(tmp_path / "off", monkeypatch)                                          # versus 關閉
    with TestClient(b, base_url="http://127.0.0.1", follow_redirects=False) as c:
        assert c.post("/api/rooms", data={"mode": "pvp_time", "card": "sq_std", "style": "together"}).status_code == 404
        assert "together" not in c.get("/rooms").text


def test_a_failed_start_stops_the_others(app, web, monkeypatch):  # noqa: F811
    r, ids = versus(app, web)
    monkeypatch.setattr(svc_of(app, ids[1]), "start", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no")))
    with pytest.raises(RuntimeError):
        r.begin()
    until(lambda: not svc_of(app, ids[0]).running)
    assert r.room.phase == "lobby" and not r.legs and svc_of(app, ids[0]).on_step is None


def test_each_phone_gets_only_its_own_details(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web)
    r.cfg.rooms.countdown_s = 0
    app.state.hub.players.change(ids[1], name="<b>Bob")
    svc_of(app, ids[1]).set_lang("en")
    qa, qb = (svc_of(app, p).subscribe() for p in ids)
    act(web, r, "begin")
    a, b = (Phone(svc_of(app, p), squat) for p in ids)
    together([a, b], 300)                                                            # 之後只有 Amy 繼續做
    a.send()
    until(lambda: steps[ids[0]] == len(squat.poses) or r.room.phase == "done")
    act(web, r, "stop")
    until(lambda: r.room.phase == "done")
    ea, eb = ([q.get_nowait() for _ in range(q.qsize())] for q in (qa, qb))
    assert sum(e["type"] == "rep" for e in ea) > sum(e["type"] == "rep" for e in eb)
    last = [e for e in eb if e["type"] == "room"][-1]
    assert set(last["players"][0]) == {"name", "color", "me", "score", "damage"} and [p["me"] for p in last["players"]] == [False, True]
    assert last["text"] == i18n.t("room.winner", "en", name="Amy") and ids[0] not in json.dumps(last)


def test_the_watcher_never_holds_back_a_safety_cue(app, web, squat):  # noqa: F811
    """房間卡住時，安全提示已經先送出了。"""
    from coach.app.session import CueRequest
    svc, seen, order = svc_of(app, "s00"), threading.Event(), []
    real = SetSession.step

    def step(self, *a):
        tick = real(self, *a)
        tick.cues.append(CueRequest("cue_hips_up", "L0", 0, a[0].ts if hasattr(a[0], "ts") else 0.0, 0.0))
        return tick

    svc.on_step = lambda *a: (order.append([e["type"] for e in list(q.queue)].count("cue")), seen.set(), [])[-1]
    q = svc.subscribe()
    SetSession.step = step
    try:
        svc.start("sq_std", source="remote", extra_cli=SIDE)
        Phone(svc, squat).send(5)
        assert seen.wait(10)
    finally:
        SetSession.step = real
        svc.stop()
    assert order[0] == 1


# ─────────────── PA1：手機出聲 ───────────────
def wavs(app, lang="zh_TW", names=("cue_go",)):  # noqa: F811
    d = app.state.service.data_dir / "cache" / "audio" / lang
    d.mkdir(parents=True, exist_ok=True)
    for n in names:
        (d / f"{n}.wav").write_bytes(b"RIFF" + lang.encode())
    (d / "manifest.json").write_text("{}", "utf-8")
    return d


def test_voice_files(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, "features.phone_voice=true")
    d = wavs(a)
    (d / "cue_not_a_cue.wav").write_bytes(b"x")
    with TestClient(a, base_url=TUNNEL) as p, TestClient(a, base_url="http://127.0.0.1") as local:
        ok = p.get("/voice/zh_TW/cue_go.wav")
        assert ok.status_code == 200 and ok.content == b"RIFFzh_TW" and ok.headers["content-type"] == "audio/wav"
        assert p.get("/static/voice.js").status_code == 200
        for bad in ("/voice/zh_TW/cue_not_a_cue.wav", "/voice/en/cue_go.wav", "/voice/fr/cue_go.wav"):
            assert p.get(bad).status_code == 404 and local.get(bad).status_code == 404, bad
        for bad in ("/voice/zh_TW/manifest.json", "/voice/zh_TW/manifest.wav", "/voice/zh_TW/..%2f..%2fcue_go.wav", "/voice/../cue_go.wav", "/voice/zh_TW/cue_go.wav/x"):
            assert p.get(bad).status_code in (403, 404), bad
        token = a.state.hub.token("s00")
        page = p.get("/cam", params={"k": token}).text
        assert '"preload": ["cue_go"]' in page and "/static/voice.js" in page and 'id="voice"' in page
    hub.shutdown(a)
    off = make(tmp_path, monkeypatch)
    with TestClient(off, base_url=TUNNEL) as p, TestClient(off, base_url="http://127.0.0.1") as local:
        assert p.get("/voice/zh_TW/cue_go.wav").status_code == 403 and p.get("/static/voice.js").status_code == 403
        assert local.get("/voice/zh_TW/cue_go.wav").status_code == 404
        assert "voice.js" not in p.get("/cam", params={"k": off.state.hub.token("s00")}).text
    hub.shutdown(off)


def test_only_one_of_laptop_and_phone_speaks(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, "features.phone_voice=true")
    svc = a.state.service
    svc.audio_enabled = True
    assert svc.audible("camera") and not svc.audible("remote")
    svc.cfg.features.phone_voice = False
    assert svc.audible("remote")
    hub.shutdown(a)


def test_phone_voice_needs_rooms():
    with pytest.raises(ValueError, match="phone_voice"):
        load_config(cli=["features.phone_camera=true", "features.phone_voice=true"])


def test_cue_events_on_the_phone_say_which_language(tmp_path, monkeypatch):
    a = make(tmp_path, monkeypatch, "features.phone_voice=true")
    pid = a.state.hub.players.add("Amy").id
    svc = svc_of(a, pid)
    svc.set_lang("en")
    with TestClient(a, base_url=TUNNEL) as p, p.websocket_connect(f"{TUNNEL.replace('https', 'wss')}/ws/cam?k={a.state.hub.token(pid)}", headers={"Origin": TUNNEL}) as ws:
        until(lambda: svc.watched)
        svc.publish({"type": "cue", "cue_id": "cue_go", "level": "L3", "text": "laptop"})       # 用筆電鏡頭：筆電出聲
        while (m := json.loads(ws.receive_text())).get("e", {}).get("type") != "cue":
            pass
        assert "lang" not in m["e"]
        svc._status |= {"source": "remote"}
        svc.publish({"type": "cue", "cue_id": "cue_go", "level": "L3", "text": "Go!"})
        while True:
            m = json.loads(ws.receive_text())
            if m.get("t") == "ev" and m["e"]["type"] == "cue":
                break
        assert m["e"]["lang"] == "en" and m["e"]["cue_id"] == "cue_go"
    hub.shutdown(a)


def test_access_patterns():
    f = dict(phone_camera=True, rooms=True)
    ok = [k for k in ("/voice/en/cue_go.wav", "/voice/zh_TW/cue_go_3.wav") if access.VOICE.fullmatch(k)]
    assert len(ok) == 2 and FLAGS and FAST and f
    assert not any(access.VOICE.fullmatch(k) for k in ("/voice/en/CUE.wav", "/voice/en/cue_../x.wav", "/voice/en/cue_go.wav\n", "/voice//cue_go.wav"))


# ─────────────── 分割畫面與名單（12/26 實測後）───────────────
def test_split_screen_shows_each_player(app, web, squat, steps):  # noqa: F811
    r, ids = versus(app, web, ("Amy", "Bob"))
    act(web, r, "begin")
    page = web.get(f"/room/{r.room.code}").text
    assert page.count("data-view=") == 2
    for p in ids:
        url = f"/api/room/{r.room.code}/view/{p}.mjpg"
        assert url in page
        before = svc_of(app, p)._viewers
        x = web.get(url, params={"max_frames": 1})
        assert x.status_code == 200 and b"image/jpeg" in x.content
        assert svc_of(app, p)._viewers == before                                     # 看完就不再畫
    assert web.get(f"/api/room/{r.room.code}/view/s00.mjpg").status_code == 404        # 不在房間裡的人
    act(web, r, "stop")


def test_people_can_be_removed_from_the_list_and_come_back(app, web):  # noqa: F811
    hub = app.state.hub
    r, (amy,) = room(app, web, names=("Amy",))
    bob = hub.players.add("Bob").id
    assert web.post("/api/rooms/remove", data={"players": [amy, bob, hub.first, "nobody"]}).status_code == 303
    shown = {p["id"] for p in hub.view()["all"]}
    assert shown == {hub.first, amy} and bob in hub.players                            # Amy 還在房間裡；Bob 的資料留著
    assert Players(hub.players.data_dir, hub.first).get(bob).hidden                    # 重開伺服器後一樣
    r.add(bob, "camera")
    assert bob in {p["id"] for p in hub.view()["all"]}
