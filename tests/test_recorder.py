"""SessionRecorder（T2.5）：不阻塞、不丟事件、video_idx 對齊、meta 狀態。"""

import json
import queue

import numpy as np
import pytest

from coach.recording.recorder import SCHEMA_VER, SessionRecorder, session_dir_name
from coach.recording.session_io import load_session
from coach.sim.rig import RigParams, render
from coach.source.base import RawFrame


def _frames(n, w=64, h=48, with_3d=True):
    for i in range(n):
        p = render(RigParams(yaw_deg=90, squat=i / max(n - 1, 1), image_wh=(w, h)), t=i / 30,
                   frame_idx=i)
        if not with_3d:
            p = p.replace(kp3d=None)
        yield RawFrame(ts=i / 30, bgr=np.full((h, w, 3), i % 255, np.uint8), frame_idx=i), p


def test_roundtrip(tmp_path):
    rec = SessionRecorder(tmp_path / "s", {"session": {"exercise": "squat"}}, fps=30)
    assert json.loads((tmp_path / "s" / "meta.json").read_text("utf-8"))["status"] == "recording"
    poses = []
    for raw, p in _frames(20):
        rec.add(raw, p, [{"kind": "phase", "t": raw.ts}] if raw.frame_idx == 5 else None)
        poses.append(p)
    d = rec.finalize({"summary": {"reps_valid": 0}})

    s = load_session(d)
    assert s.meta["status"] == "complete" and s.meta["schema_ver"] == SCHEMA_VER
    assert s.meta["stats"]["frames"] == 20 and s.meta["stats"]["video_dropped"] == 0
    assert s.meta["summary"] == {"reps_valid": 0}
    assert s.n == 20
    assert list(s.tier1["frame_idx"]) == list(range(20))
    assert list(s.tier1["video_idx"]) == list(range(20))
    assert len(s.events) == 1
    back = list(s.pose_frames())
    np.testing.assert_allclose(back[7].kp2d, poses[7].kp2d, atol=1e-5)
    np.testing.assert_allclose(back[7].kp3d, poses[7].kp3d, atol=1e-5)
    assert back[0].skeleton == "mediapipe33" and back[0].image_wh == (64, 48)
    assert (d / "video.mp4").exists()


def test_missing_kp3d_roundtrips_as_none(tmp_path):
    rec = SessionRecorder(tmp_path / "s", {}, fps=30, save_video=False)
    for raw, p in _frames(3, with_3d=False):
        rec.add(raw, p)
    s = load_session(rec.finalize())
    assert all(f.kp3d is None for f in s.pose_frames())
    assert list(s.tier1["video_idx"]) == [-1, -1, -1]
    assert not (s.dir / "video.mp4").exists()


class _FullQueue(queue.Queue):
    """模擬寫入執行緒跟不上：所有 put_nowait 都失敗。"""

    def put_nowait(self, item):
        raise queue.Full


def test_full_queue_never_blocks_and_never_loses_events(tmp_path):
    rec = SessionRecorder(tmp_path / "s", {}, fps=30)
    rec.q = _FullQueue()
    for raw, p in _frames(10):
        rec.add(raw, p, [{"kind": "rep", "i": raw.frame_idx}])
    s = load_session(rec.finalize())
    assert list(s.tier1["video_idx"]) == [-1] * 10          # 每一列都知道自己沒有影格
    assert s.meta["stats"]["video_dropped"] == 10
    assert s.meta["stats"]["events_overflow"] == 10
    assert [e["i"] for e in s.events] == list(range(10))    # 事件一個都沒丟


def test_partial_drop_keeps_alignment(tmp_path):
    """掉一幀後，後面的 video_idx 仍連續 → npz 第 i 列對到 video.mp4 的正確影格。"""
    rec = SessionRecorder(tmp_path / "s", {}, fps=30)
    orig = rec.q.put_nowait
    calls = {"n": 0}

    def flaky(item):
        if item[0] == "frame":
            calls["n"] += 1
            if calls["n"] == 3:
                raise queue.Full
        return orig(item)

    rec.q.put_nowait = flaky
    for raw, p in _frames(6):
        rec.add(raw, p)
    s = load_session(rec.finalize())
    assert list(s.tier1["video_idx"]) == [0, 1, -1, 2, 3, 4]


def test_update_meta_after_finalize(tmp_path):
    rec = SessionRecorder(tmp_path / "s", {"rir": None}, fps=30, save_video=False)
    for raw, p in _frames(2):
        rec.add(raw, p)
    rec.finalize()
    rec.update_meta(rir=2)
    m = json.loads((tmp_path / "s" / "meta.json").read_text("utf-8"))
    assert m["rir"] == 2 and m["status"] == "complete"
    assert not list((tmp_path / "s").glob("*.tmp"))


def test_add_after_finalize_is_ignored(tmp_path):
    rec = SessionRecorder(tmp_path / "s", {}, fps=30, save_video=False)
    raw, p = next(_frames(1))
    rec.add(raw, p)
    rec.finalize()
    rec.add(raw, p)
    assert rec.finalize() == tmp_path / "s"
    assert load_session(tmp_path / "s").n == 1


def test_empty_session(tmp_path):
    rec = SessionRecorder(tmp_path / "s", {}, fps=30, save_video=False)
    rec.finalize()
    m = json.loads((tmp_path / "s" / "meta.json").read_text("utf-8"))
    assert m["stats"]["frames"] == 0


def test_schema_mismatch_rejected(tmp_path):
    rec = SessionRecorder(tmp_path / "s", {}, fps=30, save_video=False)
    raw, p = next(_frames(1))
    rec.add(raw, p)
    rec.finalize()
    rec.update_meta(schema_ver=999)
    with pytest.raises(ValueError):
        load_session(tmp_path / "s")


def test_session_dir_name_is_sortable():
    n = session_dir_name("s01", "squat", "lateral")
    assert n.endswith("_s01_squat_lateral") and n[:4].isdigit()
    assert session_dir_name("s01", None, "frontal").endswith("_free_frontal")


def test_session_dir_name_distinguishes_rapid_sets():
    assert session_dir_name("s01", "squat", "lateral") != session_dir_name("s01", "squat", "lateral")


def test_empty_recording_cannot_crash_replay(tmp_path):
    from types import SimpleNamespace

    from coach.source.replay import ReplaySource

    rec = SessionRecorder(tmp_path / "s", {}, fps=30, save_video=False)
    d = rec.finalize()
    assert list(load_session(d).pose_frames()) == []
    cfg = SimpleNamespace(replay=SimpleNamespace(session=str(d), with_video=False, realtime=False))
    with pytest.raises(ValueError, match="no pose frames"):
        ReplaySource(cfg)
