"""手機鏡頭（v4 W1）：骨架經協定送進來，計數必須與直接重播相同；網路抖動、斷線都不能改變它。"""

import json
import random
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from coach.app.engine_service import EngineService
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.core.config import RemoteCfg, load_config
from coach.core.paths import REPO_ROOT
from coach.perception.tier1.remote_backend import RemotePoseBackend
from coach.recording.session_io import load_session
from coach.source.remote import RemoteChannel, RemoteSource, parse_landmarks, parse_size

GOLDEN = sorted((REPO_ROOT / "tests" / "data" / "golden").iterdir())
SQUAT = next(d for d in GOLDEN if "squat" in d.name)
PHONE_T0 = 987_654.0            # 手機時鐘（毫秒）與筆電無關


def to_json(pose, t0_ms: float = PHONE_T0, digits: int | None = None) -> str:
    """PoseFrame → 手機送出的 lm 訊息。digits：模擬 cam.js 的四捨五入。"""
    def rows(a):
        return [[float(v) if digits is None else round(float(v), digits) for v in r] for r in a]

    k = w3 = None
    if pose.ok:
        k = rows(np.column_stack([pose.kp2d, pose.vis]))
        w3 = None if pose.kp3d is None else rows(pose.kp3d)
    ts = t0_ms + pose.ts * 1000
    return json.dumps({"t": "lm", "ts": ts if digits is None else round(ts, 1), "luma": 120,
                       "k": k, "w3": w3})


def session_cfg(d):
    exp = json.loads((d / "expected.json").read_text("utf-8"))
    return load_config(profile="replay", cli=[f"source.replay.session={d.as_posix()}",
                                              f"session.exercise={exp['exercise']}",
                                              f"session.view={exp['view']}"]), exp


def count(cfg, frames, backend) -> dict:
    pipe, session = Tier1Pipeline(cfg, backend), SetSession(cfg)
    for raw in frames:
        session.step(pipe.step(raw), None)
    return session.summary().as_dict()


def direct(d, retime=lambda t: t) -> dict:
    from coach.source.replay import ReplayBackend, ReplaySource
    cfg, _ = session_cfg(d)
    frames = (replace(r, ts=retime(r.ts), truth={"pose": r.truth["pose"].replace(ts=retime(r.ts))})
              for r in ReplaySource(cfg.source))
    return count(cfg, frames, ReplayBackend())


def via_protocol(d, arrivals=None, digits=None, retime=None, gap_s=0.5) -> dict:
    """整段錄檔 → JSON → RemoteChannel → RemoteSource → 引擎。arrivals：每一幀到達筆電的時刻。"""
    cfg, _ = session_cfg(d)
    poses = list(load_session(d).pose_frames())
    now = [1000.0]
    ch = RemoteChannel(RemoteCfg(queue_size=10_000, gap_s=gap_s), clock=lambda: now[0])
    conn = ch.new_connection()
    ch.hello(conn, poses[0].image_wh)
    for i, p in enumerate(poses):
        now[0] = 1000.0 + (p.ts if arrivals is None else arrivals[i])
        lm = parse_landmarks(json.loads(to_json(p, digits=digits)))
        assert ch.push(conn, lm if retime is None else retime(lm, now[0]))
    src = RemoteSource(SimpleNamespace(remote=RemoteCfg(stall_s=0.01)), channel=ch)
    return count(cfg, src, RemotePoseBackend())


def network(n: int, seed: int, fps: float = 30.0) -> list[float]:
    """隨機延遲 20–120 ms，1% 的幀卡住 0.6 秒；TCP 保證順序，所以後面的幀跟著一起晚到。"""
    rng, last, out = random.Random(seed), 0.0, []
    for i in range(n):
        delay = rng.uniform(0.02, 0.12) + (0.6 if rng.random() < 0.01 else 0.0)
        last = max(last, i / fps + delay)
        out.append(last)
    return out


# ─────────────── 計數 ───────────────
@pytest.mark.parametrize("d", GOLDEN, ids=[d.name for d in GOLDEN])
def test_golden_via_protocol_equals_direct_replay(d):
    offset = 1000.0 - PHONE_T0 / 1000
    b = via_protocol(d)
    # 時間原點相同時，整份摘要逐位元相同（每一下的角度、秒數、原因都包含在內）。
    # 原點不同會有約 1e-4 度的差：5 秒滾動視窗的邊界剛好落在某一幀上，浮點捨入決定算不算它。
    assert b == direct(d, lambda t: (PHONE_T0 + t * 1000) / 1000.0 + offset)
    a = direct(d)
    for key in ("reps_valid", "reps_attempted", "invalid_reasons", "detections"):
        assert a[key] == b[key], key
    _, exp = session_cfg(d)
    if "reps_valid" in exp:
        assert (b["reps_valid"], b["reps_attempted"]) == (exp["reps_valid"], exp["reps_attempted"])


@pytest.mark.parametrize("seed", range(5))
def test_jitter_and_stalls_do_not_change_the_count(seed):
    s = via_protocol(SQUAT, arrivals=network(825, seed), digits=5)
    assert (s["reps_valid"], s["reps_attempted"]) == (7, 10)


def test_arrival_time_would_miscount():
    """對照組：證明上面的測試抓得到問題——改用到達時間當時間戳，同樣的網路就會數錯。"""
    got = []
    for seed in range(5):
        last = [0.0]

        def by_arrival(lm, now, last=last):
            last[0] = max(now, last[0] + 1e-3)
            return replace(lm, t=last[0])

        s = via_protocol(SQUAT, arrivals=network(825, seed), retime=by_arrival, gap_s=99.0)
        got.append((s["reps_valid"], s["reps_attempted"]))
        if got[-1] != (7, 10):
            return
    pytest.fail(f"arrival timestamps counted correctly for every seed: {got}")


# ─────────────── 時鐘與佇列 ───────────────
def _channel(**kw):
    now = [50.0]
    ch = RemoteChannel(RemoteCfg(**kw), clock=lambda: now[0])
    return ch, now


def _lm(t_s: float):
    return parse_landmarks({"ts": t_s * 1000, "k": [[0.5, 0.5, 0.9]] * 33, "luma": 100})


def test_offset_is_fixed_until_the_next_hello():
    ch, now = _channel()
    a = ch.new_connection()
    ch.hello(a, (1280, 720))
    ch.push(a, _lm(1.0))
    now[0] = 57.0                                   # 第二幀晚了 7 秒才到
    ch.push(a, _lm(1.1))
    f = [ch.pop(0) for _ in range(2)]
    assert [x.ts for x in f] == pytest.approx([50.0, 50.1])


def test_ts_keeps_increasing_after_reconnect_with_a_faster_link():
    ch, now = _channel()
    a = ch.new_connection()
    ch.hello(a, (1280, 720))
    ch.push(a, _lm(1.0))                            # 偏移含 a 連線的大延遲
    ch.push(a, _lm(1.4))                            # ts = 50.4
    b = ch.new_connection()
    ch.hello(b, (1280, 720))
    now[0] = 50.2                                   # 新偏移會讓時間倒退到 50.2
    assert ch.push(b, _lm(1.5)) and ch.push(b, _lm(1.6))
    ts = [ch.pop(0).ts for _ in range(ch.pending())]
    assert ts == sorted(ts) and len(set(ts)) == 4
    assert ts[-1] - ts[-2] == pytest.approx(0.1)


def test_gap_inserts_a_no_person_frame_and_duplicates_are_dropped():
    ch, _ = _channel(gap_s=0.5)
    a = ch.new_connection()
    ch.hello(a, (1280, 720))
    ch.push(a, _lm(1.0))
    assert not ch.push(a, _lm(1.0))
    ch.push(a, _lm(4.0))
    f = [ch.pop(0) for _ in range(3)]
    assert [x.pose.ok for x in f] == [True, False, True]
    assert f[0].ts < f[1].ts < f[2].ts and [x.frame_idx for x in f] == [0, 1, 2]


def test_new_phone_takes_over_and_queue_drops_oldest():
    ch, _ = _channel(queue_size=30)
    a, b = ch.new_connection(), ch.new_connection()
    assert not ch.push(a, _lm(0.5))                 # 還沒 hello
    ch.hello(a, (1280, 720))
    ch.hello(b, (720, 1280))
    assert not ch.push(a, _lm(1.0)) and ch.owns(b)
    for i in range(40):
        ch.push(b, _lm(1.0 + i / 30))
    assert ch.pending() == 30 and ch.dropped == 10 and ch.pop(0).size == (720, 1280)


@pytest.mark.parametrize("bad", [
    {}, {"ts": "1"}, {"ts": True, "k": None}, {"ts": float("nan"), "k": None}, {"ts": -1, "k": None},
    {"ts": 1, "k": []}, {"ts": 1, "k": [[0, 0, 1]] * 32}, {"ts": 1, "k": [[0, 0]] * 33},
    {"ts": 1, "k": [[0, 0, float("nan")]] * 33}, {"ts": 1, "k": [[1e9, 0, 1]] * 33},
    {"ts": 1, "k": [["x", 0, 1]] * 33}, {"ts": 1, "k": {"a": 1}}, {"ts": 1, "k": None, "luma": 999},
    {"ts": 1, "k": [[0, 0, 1]] * 33, "w3": [[0, 0, 99]] * 33}])
def test_bad_landmarks_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_landmarks(bad)


@pytest.mark.parametrize("bad", [{}, {"w": 0, "h": 720}, {"w": 1e9, "h": 720}, {"w": "a", "h": 1}])
def test_bad_size_is_rejected(bad):
    with pytest.raises(ValueError):
        parse_size(bad)


# ─────────────── 沒有影像的畫面 ───────────────
@pytest.mark.parametrize("wh", [(1280, 720), (720, 1280), (480, 640), (240, 320)])
def test_overlay_and_lighting_without_image(wh, tmp_path):
    svc = EngineService(audio=False)
    ch, _ = _channel()
    a = ch.new_connection()
    ch.hello(a, wh)
    ch.push(a, _lm(1.0))
    raw = ch.pop(0)
    for preview in ("full", "skeleton"):
        cfg = load_config(cli=["session.variation=sq_std", "session.exercise=squat",
                               f"web.preview={preview}"])
        pipe, session = Tier1Pipeline(cfg, RemotePoseBackend()), SetSession(cfg)
        st = pipe.step(raw)
        tick = session.step(st, None)
        img = svc._draw(cfg, st, 30.0, session, tick, None)
        assert img.shape == (wh[1], wh[0], 3)
    light = {c.name: c for c in tick.setup.checks}["lighting"]
    assert light.status == "pass" and light.value == 100


# ─────────────── EngineService：斷線重連 ───────────────
def _synthetic_poses(vid="pu_std", seconds=22.0):
    from coach.catalog import load_catalog, synthetic_overrides
    from coach.source.synthetic import SyntheticSource
    cfg = load_config(profile="synthetic", cli=[f"source.synthetic.seconds={seconds}"])
    ov = synthetic_overrides(load_catalog()[vid], cfg.source.synthetic)
    return [r.truth["pose"] for r in SyntheticSource(cfg.source, realtime=False, exercise="pushup",
                                                     variation=ov)]


def _wait(cond, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError("timeout")


def test_reconnect_keeps_the_count_and_records_no_video(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(audio=False, cli=["source.remote.stall_s=0.3", "web.camera_retry_s=0.1"])
    svc.calib_path.parent.mkdir(parents=True)
    svc.calib_path.write_text("{}", encoding="utf-8")           # 筆電的校準：remote 不該讀
    q = svc.subscribe()
    poses = _synthetic_poses()
    half = len(poses) // 2
    seen = []

    def feed(part, t0):
        conn = svc.remote.new_connection()
        svc.remote.hello(conn, (1280, 720))
        for p in part:
            _wait(lambda: svc.remote.pending() < 200)
            svc.remote.push(conn, parse_landmarks(json.loads(to_json(p, t0, digits=5))))
        _wait(lambda: svc.remote.pending() == 0)

    def collect():
        while not q.empty():
            seen.append(q.get_nowait())
        return [e["status"] for e in seen if e["type"] == "camera"]

    svc.start("pu_std", source="remote")
    feed(poses[:half], 5_000.0)
    _wait(lambda: collect()[-1:] == ["retrying"])
    before = max(e["index"] for e in seen if e["type"] == "rep")
    feed(poses[half:], 9_000_000.0)                             # 手機重新載入頁面：時鐘完全不同
    s = svc.stop()
    assert collect()[:2] == ["retrying", "ok"]
    assert before >= 1 and s["reps_attempted"] > before
    assert svc.status()["calib_loaded"] is False and s["source"] == "remote"

    rec = load_session(s["recording_dir"])
    ts = rec.tier1["ts"]
    assert (np.diff(ts) > 0).all() and (rec.tier1["video_idx"] == -1).all()
    assert rec.meta["stats"]["video_frames"] == 0
    assert not list((tmp_path / "sessions").glob("*/video.mp4"))
    # 錄檔可以重播，次數相同
    svc.start("pu_std", source="replay", replay=s["recording_dir"],
              extra_cli=["source.replay.realtime=false"])
    r = svc.wait(60)
    assert (r["reps_valid"], r["reps_attempted"]) == (s["reps_valid"], s["reps_attempted"])


def test_stop_is_prompt_while_waiting_for_a_phone():
    svc = EngineService(audio=False, cli=["recording.enabled=false"])
    svc.start("pu_std", source="remote")
    _wait(lambda: svc.status()["state"] == "running")
    t0 = time.time()
    svc.stop()
    assert time.time() - t0 < 1.5 and not svc.running


def test_cli_without_web_explains_itself():
    from coach.app.live import build
    cfg = load_config(cli=["source.kind=remote", "perception.tier1.backend=remote"])
    with pytest.raises(ValueError, match="coach.web"):
        build(cfg)


def test_recorder_converts_rotated_frames_to_one_size(tmp_path):
    from coach.recording.recorder import SessionRecorder
    ch, _ = _channel()
    a = ch.new_connection()
    ch.hello(a, (1280, 720))
    ch.push(a, _lm(1.0))
    ch.hello(a, (720, 1280))
    ch.push(a, _lm(1.1))
    rec = SessionRecorder(tmp_path / "s", {}, 30, save_video=True)
    for _ in range(2):
        raw = ch.pop(0)
        rec.add(raw, raw.pose)
    kp = [p.kp2d_px()[0] for p in load_session(rec.finalize()).pose_frames()]
    assert kp[0] == pytest.approx([640, 360]) and kp[1] == pytest.approx([360, 640], abs=0.01)


def test_push_and_pop_from_two_threads():
    ch = RemoteChannel(RemoteCfg())
    a = ch.new_connection()
    ch.hello(a, (1280, 720))
    threading.Timer(0.1, lambda: ch.push(a, _lm(1.0))).start()
    assert ch.pop(5.0) is not None
