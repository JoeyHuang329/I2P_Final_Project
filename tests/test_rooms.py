"""v4 RM1：房間、輪流模式、加入頁（docs/v4/E14 §3、§4）。"""

import json
import re
import time

import pytest
from fastapi.testclient import TestClient

from coach import i18n, progress
from coach.app.engine_service import EngineService
from coach.web import hub, rooms
from coach.web.app import create_app

TUNNEL = "https://demo-words.trycloudflare.com"
FLAGS = ["features.players=true", "features.rooms=true", "features.standards=true", "features.xp=true",
         "features.phone_camera=true", "features.phone_qr=true"]
FAST = ["rooms.turn_s=9", "rooms.time_s=9", "recording.save_video=false"]


def make(tmp_path, monkeypatch, *cli):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    i18n.set_lang("zh_TW")
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=[*FLAGS, *FAST, *cli])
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


def room(app, web, mode="pvp_time", names=("Amy", "Bob"), source="synthetic", **form):
    ids = [app.state.hub.players.add(n).id for n in names]
    r = web.post("/api/rooms", data={"mode": mode, "card": "sq_std", "players": ids} | form)
    assert r.status_code == 303, r.text
    code = r.headers["location"].split("/")[-1]
    for p in ids:
        assert web.post(f"/api/room/{code}/member", data={"player": p, "source": source}).status_code == 303
    return app.state.rooms.get(code), ids


def act(web, r, action, status=303):
    x = web.post(f"/api/room/{r.room.code}/{action}")
    assert x.status_code == status, x.text
    return x


def until(cond, s=60):
    end = time.monotonic() + s
    while not cond():
        assert time.monotonic() < end, "timeout"
        time.sleep(.01)


def play(web, r):
    n = r.room.turn
    act(web, r, "start")
    until(lambda: r.room.phase != "live")
    assert r.room.phase == "done" or r.room.turn != n, r.view()["note"]


# ─────────────── 從建房跑到結算 ───────────────
@pytest.mark.parametrize("mode", ["pve", "pvp_time", "pvp_endurance"])
def test_from_new_room_to_the_result(app, web, mode):
    r, ids = room(app, web, mode)
    assert web.get("/rooms").status_code == 200 and "Amy" in web.get(f"/room/{r.room.code}").text
    act(web, r, "begin")
    assert r.view()["phase"] == "ready" and r.current.player == ids[0]
    play(web, r)
    assert r.room.phase == "ready" and r.current.player == ids[1] and app.state.hub.host == ids[0]
    play(web, r)
    v = r.view()
    assert v["phase"] == "done" and app.state.hub.host == "s00"                     # 結束後換回建立者
    s = [r.room.match.scores[p] for p in ids]
    assert all(x.valid >= 2 for x in s) and s[0].valid == s[1].valid                # 同樣的合成動作
    if mode == "pve":
        assert v["boss"]["defeated"] == r.room.match.boss.defeated and sum(x.damage for x in s) > 0 and v["mvp_text"]
    else:
        assert v["winners"] == ids and "Amy" in v["headline"] and "Bob" in v["headline"]          # 完全一樣：平手
        assert {x.end for x in s} == {"time" if mode == "pvp_time" else "idle"} or mode == "pvp_endurance"
    page = web.get(f"/room/{r.room.code}").text
    assert v["headline"].split("：")[0] in page
    act(web, r, "begin")                                                             # 再玩一次
    assert r.room.phase == "ready" and r.room.match.scores[ids[0]].valid == 0


def test_countdown_and_only_reps_after_it(app, web):
    r, ids = room(app, web, countdown=0)
    act(web, r, "begin")
    svc = app.state.hub.get(ids[0]).service
    q = svc.subscribe()
    play(web, r)
    ev = [q.get_nowait() for _ in range(q.qsize())]
    cues = [e["cue_id"] for e in ev if e["type"] == "cue"]
    assert [c for c in cues if c.startswith("cue_go") and c != "cue_go_deeper"] == ["cue_go_3", "cue_go_2", "cue_go_1", "cue_go"] and cues.count("cue_turn_done") == 1
    s, whole = r.room.match.scores[ids[0]], next(iter(svc.summaries.values()))
    assert 0 < s.attempted < whole["reps_attempted"] and s.end == "time"             # 倒數時與時間到之後做的不算
    assert svc.on_step is None


def test_versus_win_gives_xp_only_for_real_sources(app, web, monkeypatch):
    for real in (False, True):
        r, ids = room(app, web)
        act(web, r, "begin")
        play(web, r)
        r.room.match.scores[ids[0]].valid += 5                                       # Amy 領先
        if real:
            monkeypatch.setattr(rooms, "REAL", ("synthetic",))
        play(web, r)
        got = app.state.hub.get(ids[0]).service.xp.get("versus", r.room.match_id)
        assert r.view()["winners"] == [ids[0]] and (got is not None) == real
        assert app.state.hub.get(ids[1]).service.xp.get("versus", r.room.match_id) is None
    assert "synthetic" not in progress.REAL


# ─────────────── 有人退出、中斷、重開 ───────────────
def test_leaving_before_and_during_a_turn(app, web):
    r, ids = room(app, web, "pve", names=("Amy", "Bob", "Cat"))
    act(web, r, "begin")
    act(web, r, "skip")
    assert r.current.player == ids[1] and r.room.match.scores[ids[0]].end == "left"
    r.hub.get(ids[1]).service.realtime = True                                        # 慢慢來，才來得及中途退出
    act(web, r, "start")
    until(lambda: r.leg is not None and r.leg.go_at is not None)
    hp = r.room.match.boss.max_hp
    web.post(f"/api/room/{r.room.code}/member", data={"player": ids[1], "what": "leave"})
    until(lambda: r.room.phase == "ready")
    assert r.current.player == ids[2] and r.room.match.scores[ids[1]].end == "left" and r.room.match.boss.max_hp == hp
    play(web, r)
    assert r.room.phase == "done" and set(r.view()["winners"]) <= {ids[2]}


def test_stop_keeps_the_score(app, web):
    r, ids = room(app, web, "pvp_endurance")
    r.hub.get(ids[0]).service.realtime = False
    act(web, r, "begin")
    act(web, r, "stop", 409)
    act(web, r, "start")
    act(web, r, "start", 409)
    until(lambda: r.leg is None or (r._live and r._live.scores[ids[0]].valid >= 1))
    if r.leg is not None:
        web.post(f"/api/room/{r.room.code}/stop")
    until(lambda: r.room.phase == "ready" and r.leg is None)
    assert r.room.match.scores[ids[0]].valid >= 1 and r.current.player == ids[1]


def test_a_broken_turn_is_played_again(app, web, monkeypatch):
    r, ids = room(app, web, "pve")
    act(web, r, "begin")
    svc = app.state.hub.get(ids[0]).service
    good = svc._open_source
    monkeypatch.setattr(svc, "_open_source", lambda *a: (_ for _ in ()).throw(RuntimeError("no camera")))
    act(web, r, "start")
    until(lambda: r.room.phase == "ready")
    assert r.current.player == ids[0] and r.view()["note"] == i18n.t("room.retry") and r.room.match.boss.hp == r.room.match.boss.max_hp
    monkeypatch.setattr(svc, "_open_source", good)
    play(web, r)
    assert r.current.player == ids[1] and r.room.match.scores[ids[0]].valid > 0


def test_restart_in_the_middle_of_a_turn(app, web, tmp_path, monkeypatch):
    r, ids = room(app, web, "pve")
    act(web, r, "begin")
    play(web, r)
    first = r.room.match.scores[ids[0]].model_dump()
    app.state.hub.get(ids[1]).service.realtime = True
    act(web, r, "start")
    until(lambda: r.leg is not None and r.leg.go_at is not None)
    killed = r.path.read_text("utf-8")                                                # 直接斷電
    hub.shutdown(app)
    r.path.write_text(killed, "utf-8")
    b = make(tmp_path, monkeypatch)
    again = b.state.rooms.get(r.room.code)
    assert again.room.phase == "ready" and again.current.player == ids[1]
    assert again.room.match.scores[ids[0]].model_dump() == first and again.room.match.scores[ids[1]].t0 is None
    with TestClient(b, base_url="http://127.0.0.1", follow_redirects=False) as c:
        play(c, again)
    assert again.room.phase == "done"
    hub.shutdown(b)


def test_unusable_or_old_room_files_are_ignored(app, web, tmp_path, monkeypatch):
    r, _ = room(app, web)
    good = json.loads(r.path.read_text("utf-8"))
    for name, change in (("AAAA", "{"), ("BBBB", good), ("CCCC", good | {"code": "CCCC", "used": 0}),
                         ("DDDD", good | {"code": "DDDD", "phase": "ready"}), ("EEEE", good | {"code": "EEEE", "host": "nobody"})):
        (r.path.parent / f"{name}.json").write_text(change if isinstance(change, str) else json.dumps(change), "utf-8")
    b = make(tmp_path, monkeypatch)
    assert [x.room.code for x in b.state.rooms.all()] == [r.room.code]


def test_wrong_use_is_refused(app, web):
    r, ids = room(app, web, names=("Amy",))
    assert i18n.t("room.err.players") in act(web, r, "begin", 409).text
    bob = app.state.hub.players.add("Bob").id
    web.post(f"/api/room/{r.room.code}/member", data={"player": bob, "what": "add", "card": "sq_wide"})
    assert i18n.t("room.err.same_card") in act(web, r, "begin", 409).text
    assert web.post(f"/api/room/{r.room.code}/member", data={"player": "nobody", "what": "add"}).status_code == 422
    assert web.post("/api/rooms", data={"mode": "pve", "card": "nope"}).status_code == 422
    assert web.post("/api/rooms", data={"mode": "pve", "card": "sq_std", "level": 9}).status_code == 422
    assert act(web, r, "close").headers["location"] == "/rooms" and not r.path.exists()
    assert web.get(f"/room/{r.room.code}").status_code == 404
    h, _ = room(app, web, handicap="true")
    web.post(f"/api/room/{h.room.code}/member", data={"player": h.room.members[0].player, "card": "sq_chair"})
    act(web, h, "begin")
    assert h.room.match.scores[h.room.members[0].player].weight == pytest.approx(.5 / .6, abs=.001)


# ─────────────── 對外：加入 ───────────────
@pytest.fixture
def phone(app, web):
    with TestClient(app, base_url=TUNNEL, follow_redirects=False) as c:
        yield c


def test_join_with_a_phone(app, web, phone):
    r, _ = room(app, web, names=())
    code = r.room.code
    web.post("/api/phone", json={"url": TUNNEL})
    from test_phone_link import read_qr
    url = read_qr(web.get(f"/api/room/{code}/qr").content)
    assert url == f"{TUNNEL}/join/{code}"
    page = phone.get(url, headers={"sec-fetch-site": "cross-site"})
    assert page.status_code == 200 and set(re.findall(r'(?:src|href)="(/static[^"]+)"', page.text)) == {"/static/cam.css"}
    assert phone.post(f"/join/{code}", data={"name": "  "}).status_code == 422
    ok = phone.post(f"/join/{code.lower()}", data={"name": "<i>阿明", "lang": "en"}, headers={"Origin": TUNNEL})
    assert ok.status_code == 303
    pid = r.room.members[0].player
    token = app.state.hub.token(pid)
    assert ok.headers["location"] == f"/cam?k={token}&lang=en" and phone.get(ok.headers["location"]).status_code == 200
    assert r.room.members[0].source == "remote" and app.state.hub.players.get(pid).lang == "en"
    phone.post(f"/join/{code}", data={"name": "again"}, headers={"Origin": TUNNEL})             # 重新整理：還是同一個人
    assert len(r.room.members) == 1
    big = web.get(f"/room/{code}").text
    assert "&lt;i&gt;阿明" in big and "<i>阿明" not in big and token not in big and token not in json.dumps(r.view())
    room_page = "/join/" + code
    for p in ("/rooms", f"/room/{code}", f"/api/room/{code}", f"/api/room/{code}/qr", "/insights", "/join/", room_page + "/x", "/join/ABCDE"):
        assert phone.get(p, params={"k": token}).status_code == 403, p
    assert phone.post(f"/api/room/{code}/begin", headers={"Origin": TUNNEL}).status_code == 403


def test_guessing_codes_is_slowed_down(app, web, phone):
    r, _ = room(app, web, names=())
    now = [100.0]
    app.state.rooms.throttle.clock = lambda: now[0]
    a, b = {"cf-connecting-ip": "1.1.1.1"}, {"cf-connecting-ip": "2.2.2.2"}
    good = f"/join/{r.room.code}"
    assert [phone.get("/join/ZZZZ", headers=a).status_code for _ in range(9)] == [404] * 9
    assert phone.get(good, headers=a).status_code == 200                              # 對了就重新計算
    assert [phone.get("/join/ZZZZ", headers=a).status_code for _ in range(11)] == [404] * 10 + [429]
    assert phone.get(good, headers=a).status_code == 429 and phone.get(good, headers=b).status_code == 200
    now[0] += 61
    assert phone.get(good, headers=a).status_code == 200
    t = rooms.Throttle(10, 60, lambda: now[0])
    for n in range(100):
        t.note(f"ip{n}", False)
    assert t.blocked("someone new")                                                   # 換 IP 也擋得住


def test_join_needs_the_flag_and_a_lobby(app, web, phone, tmp_path, monkeypatch):
    r, _ = room(app, web)
    act(web, r, "begin")
    late = phone.post(f"/join/{r.room.code}", data={"name": "Late"}, headers={"Origin": TUNNEL})
    assert late.status_code == 409 and len(app.state.hub.players.all()) == 3          # 沒加入就不會多出玩家
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path / "off"))
    svc = EngineService(profile="synthetic", audio=False, cli=["features.phone_camera=true"])
    with TestClient(create_app(svc), base_url=TUNNEL) as c:
        assert c.get(f"/join/{r.room.code}").status_code == 403


def test_codes(app, web):
    codes = {app.state.rooms.create("pve", "sq_std", 1, False).room.code for _ in range(rooms.MAX_ROOMS)}
    assert len(codes) == rooms.MAX_ROOMS and not set("".join(codes)) & set("0O1I")
    with pytest.raises(rooms.Refused):
        app.state.rooms.create("pve", "sq_std", 1, False)


def test_join_page_lets_the_browser_send_its_origin(app, web):
    """no-referrer 會讓瀏覽器在送出表單時把 Origin 寫成 null，手機按「加入」就變成 Forbidden（12/26 實測）。"""
    r, _ = room(app, web)
    phone = TestClient(app, base_url=TUNNEL, follow_redirects=False)
    assert phone.get(f"/join/{r.room.code}").headers["referrer-policy"] == "same-origin"
    assert phone.post(f"/join/{r.room.code}", data={"name": "Eve"}, headers={"Origin": "null"}).status_code == 403


def test_a_new_player_can_be_added_inside_the_room(app, web):
    r, ids = room(app, web, names=("Amy",))
    host, url = app.state.hub.host, f"/api/room/{r.room.code}/member"
    assert 'id="new-player"' in web.get(f"/room/{r.room.code}").text
    assert web.post(url, data={"what": "new", "name": "小明"}).status_code == 303
    assert [app.state.hub.players.name(m.player) for m in r.room.members] == ["Amy", "小明"]
    assert r.room.members[1].source == "camera" and app.state.hub.host == host
    assert web.post(url, data={"what": "new", "name": " "}).status_code == 409 and len(r.room.members) == 2
    assert web.post(url, data={"what": "add"}).status_code == 422
