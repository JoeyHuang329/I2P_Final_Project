"""v4 SK1：管理員跳過架機檢查、重新鎖定主角。"""

import json
import sys
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.catalog import variation_cli
from coach.core.config import load_config
from coach.core.paths import REPO_ROOT
from coach.perception.tier1.synthetic_backend import SyntheticBackend
from coach.perception.types import PoseFrame
from coach.recording.session_io import load_session
from coach.source.synthetic import SyntheticSource
from coach.web.app import create_app
from coach.web.plans import Item

WRONG_VIEW = "source.synthetic.yaw_deg=50"          # 側面動作卻站得有點斜：架機檢查過不了，但膝角還量得準


def run(card, skip_at=None, hidden_until=0.0, seconds=16.0, *cli):
    """回傳 (session, 每幀的事件)。skip_at 之後每幀都要求跳過，直到成功。"""
    cfg = load_config(profile="synthetic", cli=[*variation_cli(card), f"source.synthetic.seconds={seconds}", *cli])
    pipe, session, events, done = Tier1Pipeline(cfg, SyntheticBackend()), SetSession(cfg), [], None
    for raw in SyntheticSource(cfg.source, exercise=session.exercise):
        if raw.ts < hidden_until:
            pose = raw.truth["pose"]
            raw = replace(raw, truth={"pose": PoseFrame.empty(raw.ts, len(pose.vis), pose.skeleton, raw.size, raw.frame_idx)})
        st = pipe.step(raw)
        if skip_at is not None and raw.ts >= skip_at and done is None and session.skip_setup(raw.ts, st):
            done = raw.ts
        events += session.step(st).events
    session.skipped_t = done
    return session, events


def test_wrong_view_counts_after_skipping():
    blocked, _ = run("sq_std", None, 0.0, 16.0, WRONG_VIEW, "session.side_only_squat=true")
    assert blocked.state == "setup" and blocked.summary().reps_attempted == 0
    s, ev = run("sq_std", 1.0, 0.0, 16.0, WRONG_VIEW, "session.side_only_squat=true")
    out = s.summary()
    assert s.state == "counting" and out.reps_valid >= 3 and out.setup_passed_at == s.skipped_t
    skipped = [e for e in ev if e.kind == "setup_skipped"]
    assert len(skipped) == 1 and "view" in skipped[0].info["failed"] and skipped[0].info["state"] == "setup"
    assert s.frozen.phi < 55 and out.prescription["ready"]["skipped"]


def test_detectors_follow_the_view_contract_after_skipping():
    """視角不對時偵測器要自己關掉，不會因為跳過而放寬。"""
    sag = "source.synthetic.sag_events=[[6.0,3.0,20.0]]"
    side, _ = run("pu_std", 1.0, 0.0, 14.0, sag)
    front, _ = run("pu_std", 1.0, 0.0, 14.0, sag, "source.synthetic.yaw_deg=10")
    assert side.can_diagnose("PU_SAG") != "off" and side.summary().detections.get("PU_SAG")
    assert front.state == "counting" and front.can_diagnose("PU_SAG") == "off" and not front.summary().detections


def test_waits_for_a_skeleton_and_is_ignored_while_counting():
    s, _ = run("sq_std", 0.2, 2.0, 14.0, WRONG_VIEW, "session.side_only_squat=true")
    assert 2.0 <= s.skipped_t < 2.2 and s.summary().reps_valid >= 2
    late, ev = run("sq_std", 9.0, 0.0, 14.0, "session.side_only_squat=true")      # 早就在計數了
    assert late.skipped_t is None and late.setup_skipped is None and not [e for e in ev if e.kind == "setup_skipped"]


def test_skip_while_checking_the_start_position_marks_knobs_unchecked():
    normal, _ = run("pu_std", None, 0.0, 14.0)
    assert normal.summary().prescription["ready"]["ok"]
    cfg = load_config(profile="synthetic", cli=[*variation_cli("pu_std"), "source.synthetic.seconds=14"])
    pipe, s, seen = Tier1Pipeline(cfg, SyntheticBackend()), SetSession(cfg), []
    for raw in SyntheticSource(cfg.source, exercise="pushup"):
        st = pipe.step(raw)
        if s.state == "prescribe":
            seen.append(s.skip_setup(raw.ts, st))
        s.step(st)
    p = s.summary().prescription
    assert seen == [True] and s.setup_skipped["state"] == "prescribe" and s.setup_skipped["knobs"]
    assert all(p["knobs"][k]["undetermined"] >= 1 for k in s.setup_skipped["knobs"]) and s.summary().reps_valid >= 2


def test_hold_starts_after_skipping():
    s, _ = run("pl_std", 0.5, 0.0, 10.0, WRONG_VIEW)
    assert s.setup_skipped and s.summary().hold["total_s"] > 3


# ─────────────── 網頁 ───────────────
# 網頁的合成來源會照卡片擺鏡頭，要用 rig 才蓋得過；兩段式深蹲還會自己轉身，所以只從側面開始
WEB_WRONG_VIEW = "source.synthetic.rig={yaw_deg: 50}"
SIDE = ["session.side_only_squat=true"]
RECORD = [*SIDE, "recording.enabled=true", "recording.save_video=false"]
STAYS_S = 2.0                       # 檢查通過只要 1 秒：等超過這麼久還在 setup，才表示真的沒過

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    made = []

    def build(*cli):
        svc = EngineService(profile="synthetic", audio=False, realtime=True, cli=["web.synthetic_seconds=60", *cli])
        c = TestClient(create_app(svc), base_url="http://127.0.0.1", follow_redirects=False)
        c.svc = svc
        made.append(c)
        return c

    i18n.set_lang("zh_TW")
    yield build
    for c in made:
        if c.app.state.runner is not None:
            c.app.state.runner.shutdown()
        c.svc.stop()


def until(cond, s=30.0):
    end = time.monotonic() + s
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def last_tick(q):
    ticks = [e for e in list(q.queue) if e["type"] == "tick"]
    return ticks[-1] if ticks else {}


def skip(c, sid, **kw):
    return c.post("/api/skip-setup", data={"session_id": sid}, **kw)


def test_button_skips_this_set_only(client):
    c = client(WEB_WRONG_VIEW)
    q = c.svc.subscribe()
    c.svc.start("sq_std", source="synthetic", extra_cli=RECORD)
    until(lambda: last_tick(q).get("state") == "setup")
    page = c.get("/live").text
    assert 'id="skip-setup"' in page and 'id="relock"' in page
    assert skip(c, "an_older_tab").json() == {"ok": False}
    time.sleep(STAYS_S)
    assert last_tick(q)["state"] == "setup"
    assert skip(c, c.svc.current_id).json() == {"ok": True}
    until(lambda: last_tick(q)["state"] == "counting")
    assert c.post("/api/relock", data={"session_id": c.svc.current_id}).json() == {"ok": True}
    assert c.post("/api/relock", data={"session_id": "an_older_tab"}).json() == {"ok": False}
    time.sleep(0.3)
    s = c.svc.stop()
    assert s["setup_skipped"] is True and s["setup_passed_at"] is not None
    page = c.get(f"/summary/{s['session_id']}").text
    assert i18n.t("admin.skipped") in page and i18n.t("admin.skipped_knobs") in page
    assert not skip(c, s["session_id"]).json()["ok"]                                   # 已經結束
    rec = load_session(s["recording_dir"])
    assert rec.meta["summary"]["setup_skipped"] and [e for e in rec.events if e["kind"] == "setup_skipped"]
    c.svc.start("sq_std", source="synthetic", extra_cli=SIDE)                                          # 下一組不會記住
    until(lambda: c.svc.status()["state"] == "running")
    time.sleep(STAYS_S)
    assert last_tick(q)["state"] == "setup" and "setup_skipped" not in c.svc.stop()


def test_waiting_note_until_somebody_is_in_view(client, monkeypatch):
    c = client(WEB_WRONG_VIEW)
    hidden = [True]
    real = Tier1Pipeline.step

    def step(self, raw):
        if hidden[0]:
            p = raw.truth["pose"]
            raw = replace(raw, truth={"pose": PoseFrame.empty(raw.ts, len(p.vis), p.skeleton, raw.size, raw.frame_idx)})
        return real(self, raw)

    monkeypatch.setattr(Tier1Pipeline, "step", step)
    q = c.svc.subscribe()
    c.svc.start("sq_std", source="synthetic", extra_cli=SIDE)
    until(lambda: last_tick(q))
    assert "skip_waiting" not in last_tick(q)
    skip(c, c.svc.current_id)
    until(lambda: last_tick(q).get("skip_waiting"))
    assert last_tick(q)["state"] == "setup"
    hidden[0] = False
    until(lambda: last_tick(q)["state"] == "counting")
    assert "skip_waiting" not in last_tick(q)


def test_second_set_of_a_workout_is_not_skipped(client):
    c = client(WEB_WRONG_VIEW)
    q, runner = c.svc.subscribe(), c.app.state.runner
    runner.start("p1", "sunday", [Item(card="pu_std", sets=2, target=50, unit="reps", rest_s=0)], "synthetic")
    until(lambda: last_tick(q).get("state") == "setup")
    skip(c, c.svc.current_id)
    until(lambda: last_tick(q)["state"] == "counting")
    first = c.svc.current_id
    c.post("/api/plan/stop-set", data={"step": 0})
    until(lambda: c.svc.running and c.svc.current_id != first and last_tick(q)["state"] == "setup")
    time.sleep(STAYS_S)
    assert last_tick(q)["state"] == "setup" and not skip(c, first).json()["ok"]


def test_only_from_this_computer_and_behind_a_flag(client):
    c = client("features.phone_camera=true")
    k = c.app.state.phone_token
    for path in ("/api/skip-setup", "/api/relock"):
        for headers in ({"host": "demo.trycloudflare.com"}, {"host": "192.168.0.5:8765"}, {"cf-ray": "1"}):
            assert c.post(f"{path}?k={k}", data={"session_id": "x"}, headers=headers).status_code == 403
    off = client("features.admin_skip=false")
    assert skip(off, "x").status_code == 404 and 'id="skip-setup"' not in off.get("/live").text


# ─────────────── 工具 ───────────────
def test_tools_know_about_skipped_recordings(tmp_path, monkeypatch):
    sys.path.insert(0, str(REPO_ROOT / "tools"))
    import review_clip
    import validate_cards

    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=True, cli=["web.synthetic_seconds=12", WEB_WRONG_VIEW])
    q = svc.subscribe()
    svc.start("sq_std", source="synthetic", extra_cli=RECORD)
    until(lambda: last_tick(q).get("state") == "setup")
    svc.request("skip", svc.current_id)
    live = svc.wait(60)
    d = tmp_path / "sessions" / live["session_id"]
    assert live["reps_valid"] >= 2 and validate_cards.inspect(d)[2] == validate_cards.SKIPPED
    clip = review_clip.replay(d)
    assert (clip.summary["reps_valid"], clip.summary["reps_attempted"]) == (live["reps_valid"], live["reps_attempted"])
    assert "管理員跳過" in review_clip.report(clip)
    assert json.loads((d / "meta.json").read_text("utf-8"))["summary"]["setup_skipped"] is True
