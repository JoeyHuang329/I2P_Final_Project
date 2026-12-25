"""Passersby, occlusion and transient inference errors without a physical webcam."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from coach.app.engine_service import _tick_to_web
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.core.config import load_config
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.perception.tier1.mediapipe_backend import MediaPipeBackend
from coach.perception.tier1.subject_lock import Subject, SubjectLock, describe_subject
from coach.perception.tier1.synthetic_backend import SyntheticBackend
from coach.perception.types import PoseFrame
from coach.recording.recorder import SessionRecorder
from coach.recording.session_io import load_session
from coach.source.base import RawFrame
from coach.source.synthetic import SyntheticSource


def subject(x=100, y=200, scale=70, colour=1):
    hist = np.zeros(64)
    hist[colour] = 1
    return Subject(np.array([x, y], dtype=float), scale, hist)


def lock_on(lock, target):
    assert lock.choose([target], 0.0) is None
    assert lock.choose([target], 0.04) is None
    assert lock.choose([target], 0.08) == 0
    assert lock.status == "locked"


def test_reorders_candidates_without_switching():
    lock = SubjectLock()
    target = subject()
    passer = subject(300, scale=110, colour=2)
    lock_on(lock, target)
    for i in range(30):
        poses = [target, passer] if i % 2 == 0 else [passer, target]
        assert lock.choose(poses, 0.12 + i * 0.04) == i % 2
        np.testing.assert_allclose(lock.last.center, target.center)


def test_crossing_pauses_until_same_target_returns():
    lock = SubjectLock()
    target = subject()
    lock_on(lock, target)
    passer = subject(130, scale=80, colour=2)
    # Both distinct poses are visible even though the passer is very near.
    assert lock.choose([target, passer], 0.12) == 0
    assert lock.status == "locked"
    # When the target is actually hidden, never silently switch to the passer.
    assert lock.choose([], 0.14) is None
    assert lock.status == "lost"
    # Only the passerby is visible, now directly in the target's position.
    stranger = subject(100, scale=70, colour=2)
    for i in range(60):
        assert lock.choose([stranger], 0.16 + i * 0.04) is None
    np.testing.assert_allclose(lock.last.center, target.center)
    assert lock.choose([target], 2.6) is None
    assert lock.choose([target], 2.64) is None
    assert lock.choose([target], 2.68) == 0
    assert lock.status == "locked"


def test_no_silent_relock_after_absence_or_large_jump():
    lock = SubjectLock()
    target = subject()
    lock_on(lock, target)
    assert lock.choose([], 0.12) is None
    for t in (1, 2, 10, 100):
        assert lock.choose([subject(350)], t) is None
        np.testing.assert_allclose(lock.last.center, target.center)


def test_relocks_on_the_only_person_before_anything_is_counted():
    """Locked while standing, lost for a moment while lying down: must not stay lost for the whole set."""
    lock = SubjectLock(relock_after_s=1.5)
    lock.allow_relock = True
    lock_on(lock, subject())
    prone = subject(400, 420, colour=3)
    got = [lock.choose([prone], 0.12 + i * 0.04) for i in range(60)]
    assert got[:34] == [None] * 34                      # not before relock_after_s
    assert got[-20:] == [0] * 20
    np.testing.assert_allclose(lock.last.center, prone.center)


@pytest.mark.parametrize("people", [[subject(400), subject(600)], [subject(400), None]])
def test_does_not_relock_when_it_is_unclear_who_the_subject_is(people):
    lock = SubjectLock(relock_after_s=1.5)
    lock.allow_relock = True
    lock_on(lock, subject())
    for i in range(100):
        assert lock.choose(people, 0.12 + i * 0.04) is None


def test_session_allows_relock_only_until_something_counts():
    from coach.catalog import variation_cli
    for card, seconds in (("sq_std", 14), ("pl_std", 8), ("bu_no_jump", 9)):
        cfg = load_config(profile="synthetic", cli=[*variation_cli(card), "recording.enabled=false",
                                                    "session.side_only_squat=true",
                                                    f"source.synthetic.seconds={seconds}"])
        from coach.app.live import build
        source, backend, _ = build(cfg, realtime_synthetic=False)
        pipe, session, seen = Tier1Pipeline(cfg, backend), SetSession(cfg), []
        for raw in source:
            seen.append(session.nothing_counted)
            session.step(pipe.step(raw))
        assert seen[0] and not seen[-1], card
        assert seen == sorted(seen, reverse=True), card   # never allowed again once something counted


def test_multiple_people_at_start_never_acquire():
    lock = SubjectLock()
    for t in np.arange(0, 2, 0.04):
        assert lock.choose([subject(), subject(450)], t) is None
        assert lock.last is None


def test_same_colour_crossing_and_invalid_candidate_pause():
    lock = SubjectLock()
    target = subject()
    lock_on(lock, target)
    assert lock.choose([target, subject(110)], 0.12) is None
    assert lock.status == "ambiguous"
    for t in (0.16, 0.20):
        assert lock.choose([target, None], t) is None
    assert lock.choose([target, None], 0.24) == 0
    assert lock.choose([target, None], 0.28) == 0


def test_normal_movement_updates_position():
    lock = SubjectLock()
    lock_on(lock, subject())
    for i in range(1, 80):
        assert lock.choose([subject(100 + i * 2, 200 + i)], 0.08 + i * 0.04) == 0


def landmarks(x=.35, y=.45, vis=1.0):
    pts = np.tile([x, y], (J.n_joints, 1)).astype(float)
    pts[J.shoulder_left] += [-.04, -.08]
    pts[J.shoulder_right] += [.04, -.08]
    pts[J.hip_left] += [-.035, .08]
    pts[J.hip_right] += [.035, .08]
    return [SimpleNamespace(x=p[0], y=p[1], z=0, visibility=vis) for p in pts]


def fake_backend(results):
    backend = MediaPipeBackend.__new__(MediaPipeBackend)
    backend._subject = SubjectLock()
    backend._consecutive_errors = 0
    backend._last_ms = -1
    backend._mp = SimpleNamespace(Image=lambda **kw: kw["data"],
                                  ImageFormat=SimpleNamespace(SRGB=0))
    seq = iter(results)

    def detect(img, ts):
        item = next(seq)
        if isinstance(item, Exception):
            raise item
        return item

    backend._lm = SimpleNamespace(detect_for_video=detect)
    return backend


def result(*people):
    return SimpleNamespace(pose_landmarks=list(people), pose_world_landmarks=list(people))


def test_backend_recovers_from_exception_malformed_pose_and_crossing():
    target = landmarks()
    passer = landmarks(.36)
    rows = [result(target)] * 3 + [result(target, passer), RuntimeError("mock detector"),
                                  result([]), result(target), result(target), result(target)]
    backend = fake_backend(rows)
    frame = np.full((480, 640, 3), 127, np.uint8)
    outputs = [backend.infer(RawFrame(i / 30, frame, i)) for i in range(len(rows))]
    assert [p.ok for p in outputs] == [False, False, True, False, False, False, False, False, True]
    assert outputs[3].tracking_status == "ambiguous" and outputs[3].n_persons == 2
    assert outputs[4].tracking_status == "inference_error"
    assert outputs[5].kp2d.shape == (J.n_joints, 2)
    assert outputs[-1].tracking_status == "locked"


def test_low_confidence_and_nonfinite_landmarks_are_rejected():
    rgb = np.zeros((480, 640, 3), np.uint8)
    points = np.array([[p.x, p.y] for p in landmarks()])
    good = np.ones(J.n_joints)
    assert describe_subject(points, good, rgb) is not None
    assert describe_subject(points, good * .1, rgb) is None
    points[J.hip_right, 0] = np.nan
    assert describe_subject(points, good, rgb) is None


def test_session_preserves_completed_reps_and_rejects_interrupted_rep():
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat",
                      "setup.enabled=false", "source.synthetic.seconds=13",
                      "source.synthetic.noise_px=0"])
    pipeline = Tier1Pipeline(cfg, SyntheticBackend())
    session = SetSession(cfg)
    seen = []
    for raw in SyntheticSource(cfg.source, exercise="squat"):
        # Briefly block the camera in the middle of the second squat, then recover.
        if 5.0 <= raw.ts < 5.8:
            lost = PoseFrame.empty(raw.ts, J.n_joints, "mediapipe33", raw.size,
                                   raw.frame_idx, "synthetic").replace(
                                       tracking_status="ambiguous", n_persons=2)
            raw = replace(raw, truth={"pose": lost})
        state = pipeline.step(raw)
        tick = session.step(state)
        if tick.tracking_status:
            seen.append(_tick_to_web(session, tick, 30))
    summary = session.summary()
    assert summary.reps_valid >= 3
    assert summary.invalid_reasons.get("LOST_TRACKING") == 1
    assert all(x["tracking_hint"] and x["valid"] == 1 for x in seen)


def test_hold_time_does_not_increase_while_tracking_paused():
    cfg = load_config(profile="synthetic", cli=["session.exercise=plank",
                      "setup.enabled=false", "source.synthetic.seconds=8",
                      "source.synthetic.noise_px=0"])
    pipeline = Tier1Pipeline(cfg, SyntheticBackend())
    session = SetSession(cfg)
    times = []
    for raw in SyntheticSource(cfg.source, exercise="plank"):
        if 3 <= raw.ts < 5:
            lost = PoseFrame.empty(raw.ts, J.n_joints, "mediapipe33", raw.size,
                                   raw.frame_idx, "synthetic").replace(tracking_status="ambiguous")
            raw = replace(raw, truth={"pose": lost})
        tick = session.step(pipeline.step(raw))
        if tick.tracking_status:
            times.append(session.hold.effective_s)
    assert len(times) > 30 and times[0] > 0
    assert max(times) == pytest.approx(min(times))
    summary = session.summary().hold
    assert summary["break_reasons"] == {"LOST_TRACKING": 1}
    assert summary["effective_s"] > times[-1]


def test_tracking_status_recorded_and_replayed(tmp_path):
    raw = RawFrame(0.0, np.zeros((64, 64, 3), np.uint8), 0)
    pose = PoseFrame.empty(0, J.n_joints, "mediapipe33", raw.size).replace(
        tracking_status="ambiguous", n_persons=2)
    rec = SessionRecorder(tmp_path / "session", {}, fps=30, save_video=False)
    rec.add(raw, pose)
    restored = next(load_session(rec.finalize()).pose_frames())
    assert restored.tracking_status == "ambiguous" and restored.n_persons == 2

def test_backend_tracks_visible_target_while_passer_crosses_nearby():
    target = landmarks()
    passers = [landmarks(x) for x in (.85, .65, .50, .43, .40, .43, .50, .65, .85)]
    rows = [result(target)] * 3 + [result(p, target) for p in passers] + [result(target)] * 3
    backend = fake_backend(rows)
    for i, res in enumerate(rows):
        frame = np.zeros((480, 640, 3), np.uint8)
        # Distinct-coloured torsos, close to one another in the frame.
        tx, ty = int(.35 * 640), int(.45 * 480)
        if len(res.pose_landmarks) == 2:
            px = int(res.pose_landmarks[0][J.nose].x * 640)
            frame[ty-15:ty+15, px-14:px+14] = [255, 0, 0]
        frame[ty-15:ty+15, tx-14:tx+14] = [0, 0, 255]
        pose = backend.infer(RawFrame(i / 30, frame, i))
        if i >= 2:
            assert pose.ok, (i, pose.tracking_status)
            assert pose.kp2d[J.nose, 0] == pytest.approx(.35)


def test_release_forgets_the_subject_on_request():
    """SK1「重新鎖定我」：計數中也有效；畫面裡有兩個人時不會自己挑一個。"""
    lock = SubjectLock()
    old, new = subject(100), subject(500, colour=9)
    for t in range(4):
        lock.choose([old], t / 30)
    assert lock.status == "locked" and lock.choose([new], 5.0) is None and lock.status == "lost"
    lock.release()
    assert [lock.choose([new], 5 + t / 30) for t in range(1, 4)] == [None, None, 0] and lock.status == "locked"
    lock.release()
    assert lock.choose([old, new], 6.0) is None and lock.status == "ambiguous"


def test_visible_passer_does_not_change_rep_count_or_setup():
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat",
                      "source.synthetic.seconds=15", "source.synthetic.noise_px=0"])

    def count(with_passer):
        pipeline = Tier1Pipeline(cfg, SyntheticBackend())
        session = SetSession(cfg)
        for raw in SyntheticSource(cfg.source, exercise="squat"):
            people = 2 if with_passer and 0.3 <= raw.ts <= 12 else 1
            pose = raw.truth["pose"].replace(tracking_status="locked", n_persons=people)
            session.step(pipeline.step(replace(raw, truth={"pose": pose})))
        return session.summary()

    alone, with_passer = count(False), count(True)
    assert alone.reps_valid > 0
    assert (with_passer.reps_valid, with_passer.reps_attempted) == (alone.reps_valid, alone.reps_attempted)
    assert with_passer.setup_passed_at == alone.setup_passed_at


def test_short_occlusion_preserves_rep_if_original_target_returns():
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat",
                      "setup.enabled=false", "source.synthetic.seconds=13",
                      "source.synthetic.noise_px=0"])

    def count(occluded):
        pipeline = Tier1Pipeline(cfg, SyntheticBackend())
        session = SetSession(cfg)
        for raw in SyntheticSource(cfg.source, exercise="squat"):
            if occluded and 5.0 <= raw.ts < 5.13:
                pose = PoseFrame.empty(raw.ts, J.n_joints, "mediapipe33", raw.size,
                                       raw.frame_idx).replace(tracking_status="ambiguous")
                raw = replace(raw, truth={"pose": pose})
            session.step(pipeline.step(raw))
        return session.summary()

    alone, briefly_hidden = count(False), count(True)
    assert alone.reps_valid > 0
    assert briefly_hidden.reps_valid == alone.reps_valid
    assert briefly_hidden.invalid_reasons == alone.invalid_reasons
