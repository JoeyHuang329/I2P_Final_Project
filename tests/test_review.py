"""v4 RV1：檢討影片（docs/v4/E13 §1）。"""

import json
import re
import shutil
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.core.config import load_config, snapshot
from coach.perception.tier1.synthetic_backend import SyntheticBackend
from coach.recording import review
from coach.recording.recorder import SessionRecorder
from coach.recording.session_io import load_session
from coach.source.synthetic import SyntheticSource
from coach.web.app import create_app
from coach.web.review_routes import three_lines

GOLD = Path(__file__).parent / "data" / "golden"
SQUAT, PLANK = "syn_squat_lateral_7of10", "syn_plank_lateral_2breaks"


@pytest.fixture(scope="module")
def squat():
    return review.build(review.replay(GOLD / SQUAT))


# ─────────────── 資料 ───────────────
def test_every_invalid_squat_has_an_arc_a_goal_line_and_advice(squat):
    bad = [i for i in squat["items"] if not i["valid"]]
    assert len(squat["items"]) == 10 and len(bad) == 3 and squat["first"] == bad[0]["index"] and not squat["closest"]
    for it in bad:
        f = it["frames"][it["key"]]
        assert f["s"] == pytest.approx(it["measured"], abs=.1)               # 停下來的那一刻就是量到的最低角度
        at, a, b = (np.array(f["g"][k]) for k in ("at", "a", "b"))
        goal = np.array(f["g"]["goal"][1])
        assert review._angle(a - at, goal - at) == pytest.approx(it["limit"], abs=.5)      # 綠線剛好在門檻角度
        assert np.linalg.norm(goal - at) == pytest.approx(np.linalg.norm(b - at), abs=.5)
        assert np.cross(a - at, goal - at) * np.cross(a - at, b - at) > 0    # 和大腿同一側，不會翻到後面
        assert it["red"] and all(it["t0"] - .41 <= x["t"] <= it["t1"] + .41 for x in it["frames"])
        lines = three_lines(it, squat)
        assert len(lines) == 3 and f"{it['measured']:.0f}" in lines[0] and f"{it['limit']:.0f}" in lines[1]
    best = next(i for i in squat["items"] if i["index"] == squat["best"])
    assert best["valid"] and best["measured"] == min(i["measured"] for i in squat["items"])


def test_plank_uses_breaks_and_no_breaks_is_fine():
    d = review.build(review.replay(GOLD / PLANK))
    assert d["hold"] and [i["code"] for i in d["items"]] == [None, "SAG", "PIKE"] and d["best"] is None and d["first"] == 1
    assert [len(three_lines(i, d)) for i in d["items"]] == [3, 3, 3]
    assert d["items"][1]["frames"][d["items"][1]["key"]]["g"]["goal"]
    good = d["items"][0]                                       # 撐得最久的一段：每一張都在合格範圍內
    assert good["valid"] and good["t1"] - good["t0"] >= 2 and 5 < len(good["frames"]) < 260
    lo, hi = (dict(d["limits"])[f"review.limit.{k}"] for k in ("low", "high"))
    assert lo <= good["range"][0] <= good["range"][1] <= hi
    c = review.replay(GOLD / PLANK)
    c.breaks = []
    alone = review.build(c)
    assert [i["index"] for i in alone["items"]] == [0] and alone["first"] == 0 and not alone["closest"]
    for r in c.rows:
        r.signal = None
    empty = review.build(c)
    assert empty["items"] == [] and empty["first"] is None


def test_only_valid_reps_start_with_the_closest_one():
    c = review.replay(GOLD / SQUAT)
    c.reps = [r for r in c.reps if r["valid"]]
    d = review.build(c)
    m = {i["index"]: i["limit"] - i["measured"] for i in d["items"]}
    assert d["closest"] and m[d["first"]] == min(m.values()) and m[d["best"]] == max(m.values())
    c.reps = []
    assert review.build(c)["first"] is None


def row(signal, side=1.0):
    J, px = review._idx(), np.zeros((33, 2))
    for s, dx in (("left", 0), ("right", 40)):
        px[getattr(J, f"hip_{s}")], px[getattr(J, f"knee_{s}")], px[getattr(J, f"ankle_{s}")] = (dx, 0), (100 + dx, 0), (100 + dx, 100)
        px[getattr(J, f"shoulder_{s}")] = (dx - 100, 0)
    vis = np.ones(33)
    vis[J.knee_left] = side
    return review.Row(0, 0, True, px, vis, signal, "", "counting", "", 0, 0)


def test_solid_angles_have_an_arc_but_no_goal_line_and_other_moves_have_neither():
    assert review.geometry("front_knee_angle", 95, row(120.0))["goal"] is None
    assert review.geometry("jack_standard", 1, row(.5)) is None and review.geometry("burpee_posture", None, row(1.0)) is None
    assert review.geometry("knee_angle", 95, row(None)) is None
    assert review.geometry("knee_angle", 95, row(90.0, side=.1))["at"][0] == 140     # 看不清楚的那一側不用
    g = review.geometry("body_line_deg", None, row(12.0))
    assert np.allclose(g["goal"][0], (-100, 0)) and g["value"] == 12.0


# ─────────────── 錄一段有影像的，走網頁 ───────────────
def record(root: Path, name="rec", video=True, card="sq_std", seconds=12) -> Path:
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat", f"source.synthetic.seconds={seconds}", "source.synthetic.squat_depths=[1.0,0.45,1.0]"])
    pipe, src = Tier1Pipeline(cfg, SyntheticBackend()), SyntheticSource(cfg.source, exercise="squat")
    rec = SessionRecorder(root / name, {"session": {"exercise": "squat", "variation": None, "view": "lateral", "subject_id": "s00"},
                                       "config_snapshot": json.loads(snapshot(cfg))}, fps=30, save_video=video, queue_size=2000)
    s = SetSession(cfg, recorder=rec)
    for i, raw in enumerate(src):
        raw = type(raw)(**(raw.__dict__ | {"bgr": np.full((360, 640, 3), 60 + i % 180, np.uint8)})) if video else raw
        s.step(pipe.step(raw))
    summ = s.summary().as_dict()
    return rec.finalize({"summary": {k: v for k, v in summ.items() if k != "reps"} | {"source": "camera"}})


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    root = tmp_path_factory.mktemp("rv") / "sessions"
    record(root)
    record(root, "phone", video=False)
    for n, src in ((SQUAT, SQUAT), (PLANK, PLANK)):
        shutil.copytree(GOLD / src, root / n)
    return root.parent


@pytest.fixture
def web(recorded, tmp_path, monkeypatch):
    shutil.copytree(recorded, tmp_path, dirs_exist_ok=True)
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=["features.highlights=true"])
    with TestClient(create_app(svc), base_url="http://127.0.0.1", follow_redirects=False) as c:
        c.svc, c.data = svc, tmp_path
        yield c
        svc.stop()
    i18n.set_lang("zh_TW")


def ready(c, sid, s=60):
    end = time.monotonic() + s
    while (r := c.get(f"/api/review/{sid}").json())["status"] == "working":
        assert time.monotonic() < end
        time.sleep(.05)
    return r


def test_numbers_match_the_explanation_in_the_recording(web):
    d = ready(web, "rec")
    live = {e["rep"]["index"]: e["explain"] for e in load_session(web.data / "sessions" / "rec").events if e["kind"] == "rep"}
    assert d["video"] and [i["index"] for i in d["items"]] == sorted(live) and any(not i["valid"] for i in d["items"])
    saved = json.loads((web.data / "reviews" / "rec" / "player.json").read_text("utf-8"))
    for it in saved["items"]:
        want = live[it["index"]]
        assert it["valid"] == want["valid"] and it["measured"] == pytest.approx(want["findings"][0]["measured"], abs=.01)
        assert it["limit"] == want["findings"][0]["limit"] and it["explain"]["findings"][0]["code"] == want["findings"][0]["code"]


def test_text_follows_the_language_without_recomputing(web, monkeypatch):
    d = ready(web, "rec")
    bad = next(i for i in d["items"] if not i["valid"])
    assert "需要" in bad["lines"][1] and "下次怎麼做" in bad["lines"][2]
    monkeypatch.setattr(review, "replay", lambda *a: pytest.fail("replayed again"))
    i18n.set_lang("en")
    d = web.get("/api/review/rec").json()
    bad = next(i for i in d["items"] if not i["valid"])
    assert "not counted" in bad["title"] and "to go" in bad["lines"][1] and not re.search("[\u4e00-\u9fff]", json.dumps(d, ensure_ascii=False))
    assert not re.search("[\u4e00-\u9fff]", web.get("/review/rec").text.replace("中文", ""))


def test_frames_only_inside_a_rep(web):
    d = ready(web, "rec")
    v = {f["v"] for i in d["items"] for f in i["frames"]}
    pick = d["items"][1]["frames"][10]["v"]
    r = web.get(f"/api/review/rec/frame/{pick}.jpg")
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert r.headers["content-type"] == "image/jpeg" and img.shape == (540, 960, 3) and abs(img.mean() - 60 - pick % 180) < 4   # 真的是那一格
    assert 0 not in v and web.get("/api/review/rec/frame/0.jpg").status_code == 404
    assert web.get("/api/review/rec/frame/999999.jpg").status_code == 404 and web.get("/api/review/nope").status_code == 404
    assert web.get("/api/review/..%2Frec").status_code == 404


def test_frames_do_not_recompute_the_fingerprint(web, monkeypatch):
    d = ready(web, "rec")
    monkeypatch.setattr(review, "stamp", lambda *a: pytest.fail("fingerprint for every frame"))
    for f in d["items"][0]["frames"][:5]:
        assert web.get(f"/api/review/rec/frame/{f['v']}.jpg").status_code == 200


def test_phone_recording_has_only_the_skeleton(web):
    d = ready(web, "phone")
    assert not d["video"] and any(i18n.t("review.no_video") == n for n in d["notes"]) and d["items"][0]["frames"][0]["p"]
    v = d["items"][0]["frames"][0]["v"]
    assert web.get(f"/api/review/phone/frame/{max(v, 0)}.jpg").status_code == 404


def test_nothing_runs_while_somebody_trains(web, monkeypatch):
    busy = threading.Event()
    busy.set()
    monkeypatch.setattr(web.app.state.reviews, "busy", busy.is_set)
    r = web.get("/api/review/rec").json()
    assert r == {"status": "busy", "text": i18n.t("review.busy")} and not (web.data / "reviews").exists()
    assert web.get("/api/review/rec/video.webm").json()["status"] == "busy"
    busy.clear()
    real = review.replay

    def interrupted(d, stop):                                                # 重播到一半有人開始訓練
        busy.set()
        return real(d, stop)

    monkeypatch.setattr(review, "replay", interrupted)
    assert ready(web, "rec")["status"] == "busy" and not (web.data / "reviews" / "rec" / "player.json").exists()
    busy.clear()
    monkeypatch.setattr(review, "replay", real)
    d = ready(web, "rec")
    assert d["status"] == "ready"
    busy.set()
    assert web.get(f"/api/review/rec/frame/{d['items'][0]['frames'][0]['v']}.jpg").status_code == 409


def test_broken_recordings_do_not_crash(web):
    s = web.data / "sessions"
    (s / "rec" / "video.mp4").write_bytes((s / "rec" / "video.mp4").read_bytes()[:3000])       # 影片斷在中間
    d = ready(web, "rec")
    assert d["status"] == "ready"
    assert web.get(f"/api/review/rec/frame/{d['items'][-1]['frames'][-1]['v']}.jpg").status_code == 404
    (s / SQUAT / "tier1.npz").write_bytes(b"not a zip")
    assert ready(web, SQUAT) == {"status": "failed", "text": i18n.t("review.failed")}
    assert ready(web, PLANK)["notes"]


def test_download_is_a_webm_the_browser_can_play(web):
    end = time.monotonic() + 60
    while (r := web.get("/api/review/phone/video.webm")).status_code == 202:
        assert r.json()["status"] == "working" and time.monotonic() < end
        time.sleep(.1)
    assert r.headers["content-type"] == "video/webm" and r.content[:4] == b"\x1a\x45\xdf\xa3"
    f = next((web.data / "reviews" / "phone").glob("review_zh_TW_*.webm"))
    cap = cv2.VideoCapture(str(f))
    ok, img = cap.read()
    cap.release()
    assert ok and img.shape[1] == review.W


def test_link_only_where_there_is_a_recording(web, tmp_path):
    assert 'href="/review/rec"' in web.get("/summary/rec").text and "/review/" in web.get("/insights").text
    web.svc.summaries["memory"] = json.loads((web.data / "sessions" / "rec" / "meta.json").read_text("utf-8"))["summary"]
    assert "/review/memory" not in web.get("/summary/memory").text


def test_tool_report_in_english():
    with i18n.using("en"):
        text = review.report(review.replay(GOLD / SQUAT))
    assert "7 valid / 10 attempted" in text and text.count("| invalid |") == 3 and not re.search("[\u4e00-\u9fff]", text)
