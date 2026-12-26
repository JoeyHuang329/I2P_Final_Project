"""v4 A2：整場執行。伺服器推進；重新整理、重複按、重開、斷線都不會重複開始或跳過一組。"""

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web.app import create_app
from coach.web.plans import Item
from coach.web.remote_routes import phone_event

MENU = [("pu_std", 2, 2, "reps"), ("sq_std", 1, 2, "reps"), ("pl_std", 1, 3, "seconds")]


def items(rest_s=0, menu=MENU):
    return [Item(card=c, sets=s, target=t, unit=u, rest_s=rest_s) for c, s, t, u in menu]


def make(tmp_path, monkeypatch, *cli, realtime=False):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=realtime, cli=list(cli))
    c = TestClient(create_app(svc), base_url="http://127.0.0.1", follow_redirects=False)
    c.svc, c.runner = svc, c.app.state.runner

    def saved():
        with c.runner._lock:                     # 轉換是「改狀態＋存檔」一起做，不要讀到中間
            return json.loads((tmp_path / "plans" / "run.json").read_text("utf-8"))

    c.saved = saved
    return c


@pytest.fixture
def app(tmp_path, monkeypatch):
    made = []

    def build(*cli, **kw):
        made.append(make(tmp_path, monkeypatch, *cli, **kw))
        return made[-1]

    i18n.set_lang("zh_TW")
    yield build
    for c in made:
        if c.runner is not None:
            c.runner.shutdown()
        c.svc.stop()
    i18n.set_lang("zh_TW")


def until(cond, s=40.0):
    end = time.monotonic() + s
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def go(c, rest_s=0, source="synthetic", menu=MENU):
    assert c.runner.start("p1", "sunday", items(rest_s, menu), source)


def ends(c):
    return [(s["item"], s["set"], s["end"]) for s in c.saved()["sets"]]


ALL = [(0, 0, "target"), (0, 1, "target"), (1, 0, "target"), (2, 0, "target")]


# ─────────────── 從頭到尾 ───────────────
def test_three_items_run_to_the_end_without_touching_anything(app, monkeypatch):
    """途中一直重新整理、重複按開始、想另外開一組，都不影響。

    最後一組做完後先停在門口，等這裡不再按按鈕才讓整場結束：結束之後的「開始」本來就該開新的一場，
    不擋住的話，電腦忙的時候最後一次按會剛好落在結束之後（E16 §3.1）。
    """
    c = app()
    q = c.svc.subscribe()
    real_wait, last_done, let_go = c.svc.wait, threading.Event(), threading.Event()

    def wait(*a, **k):
        summ = real_wait(*a, **k)
        if c.runner.step == len(ALL) - 1:
            last_done.set()
            let_go.wait(60)
        return summ

    monkeypatch.setattr(c.svc, "wait", wait)
    with c:                                          # 所有請求共用一個事件迴圈，不要每次都新開一對 socket
        run_and_click(c, last_done)
        let_go.set()
        c.runner._join()
        check_everything_ran_once(c, q)


def run_and_click(c, last_done):
    c.post("/api/plan/activate", headers={"X-Coach-Plan": "1"}, json={"source": "rules", "days": [
        {"weekday": "sunday", "items": [i.model_dump() for i in items(1)]}]})
    start = {"weekday": "sunday", "source": "synthetic"}
    assert c.post("/api/plan/start", data=start).headers["location"] == "/live"
    end, finished = time.monotonic() + 100, False
    while not finished:
        finished = last_done.is_set()                # 做完之後再完整按一輪
        assert c.runner.running and time.monotonic() < end
        assert c.post("/api/plan/start", data=start).status_code == 303
        c.post("/api/plan/resume")
        c.post("/api/start", data={"variation": "sq_std", "source": "synthetic"})
        for page in ("/", "/live", "/rest"):
            assert c.get(page).status_code in (200, 303)
        time.sleep(0.05)


def check_everything_ran_once(c, q):
    run = c.saved()
    assert run["status"] == "completed" and run["phase"] == "done" and ends(c) == ALL
    assert [s["valid"] for s in run["sets"][:3]] == [2, 2, 2] and run["sets"][3]["hold_s"] >= 3
    ev = [e for e in list(q.queue) if e["type"] in ("plan", "cue")]
    phases = [(e["phase"], e["step"]) for e in ev if e["type"] == "plan"]
    assert sorted(set(phases)) == sorted([("set", 0), ("rest", 1), ("set", 1), ("rest", 2), ("set", 2),
                                          ("rest", 3), ("set", 3), ("done", 4)])
    said = [e["cue_id"] for e in ev if e["type"] == "cue"]
    assert said.count("cue_target_hit") == 4 and said.count("cue_rest_over") == 3 and said[-1] == "cue_session_done"
    page = c.get("/rest").text
    assert i18n.t("plan.done_title") in page and page.count(i18n.t("plan.end.target")) == 4


# ─────────────── 三種結束 ───────────────
def test_stop_this_set_moves_on_and_end_finishes_the_workout(app):
    c = app(realtime=True)
    go(c, rest_s=600)
    until(lambda: c.svc.running)
    assert c.post("/api/plan/stop-set", data={"step": 5}).status_code == 303      # 別的步驟的按鈕：忽略
    assert c.svc.running
    c.post("/api/plan/stop-set", data={"step": 0})
    until(lambda: c.runner.run.phase == "rest")
    assert ends(c) == [(0, 0, "stopped")]
    c.post("/api/plan/stop-set", data={"step": 0})                                # 按兩下
    c.post("/api/plan/skip-rest", data={"step": 0})                               # 上一步的跳過
    assert c.runner.run.phase == "rest" and c.get("/live").headers["location"] == "/rest"
    c.post("/api/plan/skip-rest", data={"step": 1})
    until(lambda: c.svc.running)
    c.post("/api/plan/skip-rest", data={"step": 1})
    c.post("/api/stop")                                                           # 舊頁面的按鈕也算提早結束這組
    until(lambda: c.runner.run.phase == "rest")
    assert ends(c)[-1] == (0, 1, "stopped") and (c.runner.run.item, c.runner.run.set) == (1, 0)
    c.runner.skip_rest(2)
    until(lambda: c.svc.running)
    assert c.post("/api/plan/end").headers["location"] == "/rest"
    run = c.saved()
    assert run["status"] == "ended" and ends(c)[-1] == (1, 0, "session_ended") and not c.svc.running
    assert i18n.t("plan.ended_title") in c.get("/rest").text


def test_end_during_rest_starts_nothing(app):
    c = app()
    go(c, rest_s=600)
    until(lambda: c.runner.run.phase == "rest")
    c.runner.end()
    assert c.saved()["status"] == "ended" and ends(c) == ALL[:1]
    time.sleep(0.3)
    assert not c.svc.running
    go(c)                                                                         # 可以再開新的一場，舊的留底
    assert len(list((c.svc.data_dir / "plans" / "runs").glob("*.json"))) == 1


# ─────────────── 中斷與重開 ───────────────
def test_restart_during_rest_continues_with_the_next_set(app):
    a = app()
    go(a, rest_s=600)
    until(lambda: a.runner.run.phase == "rest")
    a.runner.shutdown()
    assert a.saved()["phase"] == "rest"
    b = app()
    time.sleep(0.2)
    assert not b.svc.running and b.runner.run.phase == "paused"                   # 不會自己打開鏡頭
    assert i18n.t("plan.resume") in b.get("/").text
    b.post("/api/plan/start", data={"weekday": "sunday"})                         # 不會蓋掉沒做完的那場
    assert ends(b) == ALL[:1]
    b.post("/api/plan/resume")
    b.post("/api/plan/resume")
    assert b.runner.run.phase == "rest" and b.runner.snapshot()["rest_left_s"] > 500   # 接著休息
    for _ in range(3):
        step = b.runner.step
        until(lambda: b.runner.run.phase == "rest")
        b.runner.skip_rest(b.runner.step)
        until(lambda: b.runner.step > step)                                       # noqa: B023
    until(lambda: not b.runner.running)
    assert ends(b) == ALL and b.saved()["status"] == "completed"


def test_restart_during_a_set_repeats_that_set(app):
    a = app(realtime=True)
    go(a)
    until(lambda: a.svc.running)
    killed = (a.svc.data_dir / "plans" / "run.json").read_bytes()                 # 直接斷電：檔案停在這裡
    a.runner.shutdown()                                                           # 正常關閉：自己記下中斷
    assert ends(a) == [(0, 0, "interrupted")]
    for raw in (killed, a.runner.path.read_bytes()):
        a.runner.path.write_bytes(raw)
        b = app()
        assert b.runner.run.phase == "paused" and b.runner.run.sets[-1].end == "interrupted"
        assert len(b.runner.run.sets) == 1
    b.runner.resume()
    until(lambda: not b.runner.running)
    b.runner._join()
    assert ends(b) == [(0, 0, "interrupted"), *ALL]


def test_shutdown_right_after_the_target_does_not_start_another_set(app, monkeypatch):
    c = app()
    real = c.runner._record

    def record(run, end, summ):
        real(run, end, summ)
        c.runner._intent = "interrupted"

    monkeypatch.setattr(c.runner, "_record", record)
    go(c)
    c.runner._thread.join(30)
    assert not c.svc.running and ends(c) == ALL[:1]
    assert app().runner.run.set == 1                                              # 沒開始的那組不會記成中斷


def test_engine_error_pauses_instead_of_skipping(app, monkeypatch):
    c = app()
    monkeypatch.setattr(c.svc, "_open_source", lambda *a: (_ for _ in ()).throw(RuntimeError("no camera")))
    go(c)
    until(lambda: c.runner.run.phase == "paused")
    assert ends(c) == [(0, 0, "interrupted")] and (c.runner.run.item, c.runner.run.set) == (0, 0)
    assert i18n.t("plan.interrupted") in c.get("/rest").text
    monkeypatch.undo()
    monkeypatch.setenv("COACH_DATA_DIR", str(c.svc.data_dir))
    c.runner.resume()
    until(lambda: not c.runner.running)
    assert ends(c)[1:] == ALL


def test_source_that_runs_out_is_not_a_finished_set(app, monkeypatch):
    from coach.web import plan_runner
    monkeypatch.setattr(plan_runner, "SYNTHETIC_S", 1)
    c = app()
    go(c)
    until(lambda: c.runner.run.phase == "paused")
    assert ends(c) == [(0, 0, "interrupted")]


def test_waits_for_ai_analysis(app):
    from coach.web import coach_analysis
    c = app()
    with coach_analysis.busy:
        go(c)
        until(lambda: c.runner.snapshot()["note"] == i18n.t("plan.busy"))
        assert not c.svc.running
    until(lambda: c.runner.step >= 1)


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe", b"[]", b'{"id":"x"}'])
def test_broken_run_file_is_ignored(app, content, tmp_path):
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans" / "run.json").write_bytes(content)
    c = app()
    assert c.runner.run is None and c.get("/").status_code == 200 and c.get("/rest").headers["location"] == "/"
    go(c)
    until(lambda: not c.runner.running)


# ─────────────── 頁面 ───────────────
@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_rest_day_offers_every_day_in_both_languages(app, lang):
    from datetime import datetime

    from coach.web.workout_plan import DAY_NAMES
    i18n.set_lang(lang)
    c = app()
    today = datetime.now().weekday()
    days = [DAY_NAMES[(today + n) % 7] for n in (1, 3)]
    c.post("/api/plan/activate", headers={"X-Coach-Plan": "1"}, json={"source": "rules", "days": [
        {"weekday": d, "items": [items(600)[0].model_dump()]} for d in days]})
    page = c.get("/").text
    assert all(f'value="{d}"' in page for d in days) and i18n.t("today.start_anyway") in page
    c.post("/api/plan/start", data={"weekday": days[1], "source": "synthetic"})
    assert c.saved()["weekday"] == days[1]
    for want in ("rest", "paused", "done"):
        if want == "paused":
            c.runner.shutdown()
            c = app()
        elif want == "done":
            c.runner.end()
        until(lambda: c.runner.run.phase == want)                                 # noqa: B023
        pages = c.get("/rest").text + c.get("/").text + json.dumps(c.runner.snapshot())
        assert "plan." not in pages.replace("plan-", "") and "today." not in pages, want


def test_free_practice_is_untouched_while_a_run_is_paused(app):
    c = app("web.synthetic_seconds=5")
    monkey = c.runner
    go(c, rest_s=600)
    until(lambda: monkey.run.phase == "rest")
    monkey.shutdown()
    c = app("web.synthetic_seconds=5")
    r = c.post("/api/start", data={"variation": "pu_std", "source": "synthetic"})
    assert r.headers["location"] == "/live"
    assert "plan-bar" not in c.get("/live").text and c.runner.current() is None
    c.post("/api/plan/resume")                                                    # 自由練習還沒結束
    assert c.runner.run.phase == "paused"
    assert "target" not in c.svc.wait(30)


def test_flag_off(app):
    c = app("features.plan_runner=false")
    assert c.runner is None and c.get("/rest").status_code == 404 and c.get("/live").status_code == 200
    assert c.post("/api/plan/start", data={"weekday": "monday"}).status_code == 404


# ─────────────── 手機 ───────────────
def test_phone_event_has_no_private_fields(app):
    c = app()
    go(c, rest_s=600)
    until(lambda: c.runner.run.phase == "rest")
    e = phone_event(c.runner.current())
    assert e["type"] == "plan" and e["rest_left_s"] and e["name"] and e["goal"] and e["last"]
    assert str(c.svc.data_dir) not in json.dumps(e) and "sid" not in json.dumps(e)


def test_phone_drops_during_rest_then_nobody_in_frame(app):
    """休息時斷線 → 時間到了仍停在等手機；接回來但沒有人 → 停在架機檢查；人回來才繼續計數。"""
    from test_remote_routes import ORIGIN, TUNNEL, WS
    from test_remote_source import _synthetic_poses, to_json

    c = app("features.phone_camera=true", "recording.enabled=false", "source.remote.stall_s=0.3",
            "web.camera_retry_s=0.1", "perception.tier1.backend=mediapipe")
    phone = TestClient(c.app, base_url=TUNNEL)
    url = f"{WS}?k={c.app.state.phone_token}"
    poses = _synthetic_poses(seconds=14)
    hello = {"t": "hello", "w": 1280, "h": 720}

    def feed(ws, done):
        for i, p in enumerate(poses):
            if done():
                return
            ws.send_text(to_json(p))
            time.sleep(0.004 if i % 5 else 0.01)

    def recv(ws, pred):
        for _ in range(3000):
            m = ws.receive_json()
            if m["t"] == "ev" and pred(m["e"]):
                return m["e"]
        raise AssertionError("not received")

    with phone.websocket_connect(url, headers=ORIGIN) as ws:
        ws.send_json(hello)
        go(c, rest_s=2, source="remote", menu=[("pu_std", 2, 2, "reps")])
        until(lambda: c.svc.running)
        feed(ws, lambda: c.runner.step == 1)
        until(lambda: c.runner.run.phase == "rest")
        e = recv(ws, lambda e: e["type"] == "plan" and e["phase"] == "rest")
        assert e["rest_left_s"] == 2 and "2/2" in e["where"]
    until(lambda: c.runner.run.phase == "set" and c.svc.status().get("camera") == "retrying")
    time.sleep(0.5)
    assert c.runner.step == 1 and c.svc.running                                   # 沒有手機：不算完成、不跳過
    with phone.websocket_connect(url, headers=ORIGIN) as ws:
        ws.send_json(hello)
        assert recv(ws, lambda e: e["type"] == "plan")["phase"] == "set"          # 重連後馬上知道進度
        t0 = time.perf_counter() * 1000
        for i in range(60):
            ws.send_json({"t": "lm", "ts": t0 + 33 * i, "k": None, "w3": None, "luma": 90})
            time.sleep(0.005)
        tick = recv(ws, lambda e: e["type"] == "tick" and e.get("setup"))
        assert tick["state"] == "setup" and tick["valid"] == 0 and tick["target"]["left"] == 2
        time.sleep(0.3)
        assert c.runner.step == 1
        ws.send_json(hello)
        feed(ws, lambda: c.runner.step == 2)
        until(lambda: not c.runner.running)
    assert ends(c) == [(0, 0, "target"), (0, 1, "target")] and c.saved()["source"] == "remote"


def test_a_locked_run_file_does_not_stop_the_workout(app, monkeypatch):
    """Windows：別的程式開著檔案時 os.replace 會被拒絕。短暫的重試；一直不行就照常練完。"""
    from coach.recording import recorder
    real, fail = recorder.os.replace, {"n": 3}

    def replace(a, b):
        if str(b).endswith("run.json") and fail["n"] > 0:
            fail["n"] -= 1
            raise PermissionError(5, "in use")
        return real(a, b)

    monkeypatch.setattr(recorder.os, "replace", replace)
    c = app()
    go(c, menu=[("pu_std", 1, 1, "reps")])
    until(lambda: not c.runner.running)
    assert ends(c) == [(0, 0, "target")]
    monkeypatch.setattr(recorder.time, "sleep", lambda s: None)
    fail["n"] = 10**6
    c.runner.path.unlink()
    go(c, menu=[("pu_std", 1, 1, "reps")])
    c.runner._thread.join(40)
    assert c.runner.run.status == "completed" and not c.runner.path.exists()
