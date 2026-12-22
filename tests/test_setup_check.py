"""架機檢核器（T2.6）：W2 驗收要求「太近、太暗、相機歪」會被擋下。"""

import numpy as np
import pytest

from coach.app.pipeline import Tier1Pipeline
from coach.core.config import load_config
from coach.core.registry import POSE_BACKENDS
from coach.engine.setup_check import SetupValidator
from coach.plugins import load_all
from coach.sim.rig import RigParams, blank_frame, render
from coach.source.base import RawFrame


def run_setup(exercise="squat", view="lateral", seconds=2.0, bg=None, n_persons=1,
              roll_calib=None, empty=False, num_poses=2, **rig):
    load_all()
    cfg = load_config(profile="synthetic")
    pipe = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1))
    v = SetupValidator(cfg.setup, exercise, view, cfg.filtering.min_visibility, num_poses)
    p = RigParams(**{"yaw_deg": 90, **rig})
    img = blank_frame(p.image_wh) if bg is None else bg
    rng = np.random.default_rng(0)
    rep = None
    for i in range(int(seconds * 30)):
        t = i / 30
        truth = None if empty else render(p, t=t, frame_idx=i, rng=rng, noise_px=1.0)
        if truth is not None and n_persons != 1:
            truth = truth.replace(n_persons=n_persons)
        st = pipe.step(RawFrame(ts=t, bgr=img, frame_idx=i,
                                truth=None if truth is None else {"pose": truth}))
        rep = v.step(st, roll_calib)
    return rep


def status(rep, name):
    return next(c for c in rep.checks if c.name == name)


def test_side_view_squat_passes_and_becomes_ready():
    rep = run_setup()
    assert all(c.status == "pass" for c in rep.checks), rep.checks
    assert rep.ready and rep.held_s >= 1.0


def test_single_pose_mode_reports_unknown_not_pass():
    """num_poses = 1：看不到第二個人，清單要誠實顯示「沒看」，但不擋放行。"""
    rep = run_setup(num_poses=1)
    c = status(rep, "single_person")
    assert c.status == "unknown" and c.reason == "single_pose_mode"
    assert rep.ready


def test_other_person_still_rejected_in_single_pose_mode():
    rep = run_setup(num_poses=1, n_persons=2)
    assert status(rep, "single_person").reason == "others_in_frame"


def test_ready_needs_hold_time():
    rep = run_setup(seconds=0.5)
    assert rep.all_pass and not rep.ready


def test_too_close_rejected():
    rep = run_setup(distance_m=2.2)
    assert not rep.ready
    assert status(rep, "distance").reason == "too_close"


def test_too_far_rejected():
    rep = run_setup(distance_m=7.0)
    assert not rep.ready
    assert status(rep, "distance").reason == "too_far"


def test_too_dark_rejected():
    dark = np.full((720, 1280, 3), 20, np.uint8)
    rep = run_setup(bg=dark)
    assert not rep.ready
    assert status(rep, "lighting").reason == "too_dark"


def test_camera_tilted_rejected_live_estimate():
    rep = run_setup(roll_deg=15)
    c = status(rep, "level")
    assert not rep.ready and c.reason == "tilted"
    assert c.value == pytest.approx(15, abs=2)


def test_calibrated_roll_takes_precedence():
    rep = run_setup(roll_deg=0, roll_calib=12.0)
    assert status(rep, "level").reason == "tilted"


def test_wrong_view_rejected_with_direction_hint():
    rep = run_setup(yaw_deg=0, view="lateral")
    assert status(rep, "view").reason == "turn_more_sideways"
    rep = run_setup(yaw_deg=90, view="frontal")
    assert status(rep, "view").reason == "turn_more_frontal"


def test_frontal_view_passes_when_requested():
    assert run_setup(yaw_deg=0, view="frontal").ready


def test_other_person_rejected():
    rep = run_setup(n_persons=2)
    assert not rep.ready
    assert status(rep, "single_person").reason == "others_in_frame"


def test_nobody():
    rep = run_setup(empty=True, seconds=0.3)
    assert not rep.ready
    assert status(rep, "single_person").reason == "nobody"


def test_pushup_level_unknown_without_calibration_does_not_block():
    """伏地挺身預備姿勢量不到翻滾角 → unknown（顯示「沒看」），但不擋放行。"""
    rep = run_setup(exercise="pushup")
    assert status(rep, "level").status == "unknown"
    assert status(rep, "level").status != "fail"


def test_squatting_person_level_unknown_not_fail():
    """蹲著時軀幹前傾不能被誤判成相機歪。"""
    rep = run_setup(squat=1.0)
    assert status(rep, "level").status == "unknown"



# ── v1 包 C：「保持不動」從「光線」拆出來，並附上數值與關節名稱 ──
def test_lighting_and_steady_are_separate_checks():
    rep = run_setup(seconds=2.0)
    names = [c.name for c in rep.checks]
    assert names == ["full_body", "distance", "level", "view", "lighting", "steady", "single_person"]
    assert status(rep, "lighting").lim == (45.0, 255.0)
    assert status(rep, "steady").status == "pass"


def test_dark_room_fails_lighting_not_steady():
    dark = np.full((720, 1280, 3), 20, np.uint8)
    rep = run_setup(bg=dark)
    assert status(rep, "lighting").status == "fail" and status(rep, "steady").status == "pass"


def test_describe_shows_numbers_and_joint_names():
    from coach import i18n
    from coach.app.setup_text import describe
    from coach.engine.setup_check import CheckResult

    i18n.set_lang("zh_TW")
    c = CheckResult("lighting", "fail", 38.0, "", "too_dark", (45.0, 255.0))
    assert "38" in describe(c) and "45" in describe(c)
    c = CheckResult("full_body", "fail", 0.8, "", "joints_not_visible", joints=("wrist_right", "ankle_left"))
    d = describe(c)
    assert "右手腕" in d and "左腳踝" in d
    i18n.set_lang("en")
    assert "right wrist" in describe(c)
    i18n.set_lang("zh_TW")


def motion_setup(seconds, fps=30, perturb=None, skip=(), seed=42):
    """Exercise setup on realistic noisy landmarks, with optional tracker gaps."""
    load_all()
    cfg = load_config(profile="synthetic")
    pipe = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1))
    validator = SetupValidator(cfg.setup, "squat", "lateral", cfg.filtering.min_visibility)
    p = RigParams(yaw_deg=90)
    img = blank_frame(p.image_wh)
    rng = np.random.default_rng(seed)
    reports = []
    for i in range(int(seconds * fps)):
        t = i / fps
        if any(a <= t < b for a, b in skip):
            continue
        pose = render(p, t=t, frame_idx=i, rng=rng, noise_px=1.)
        if perturb:
            pose = perturb(pose, t, rng)
        st = pipe.step(RawFrame(ts=t, bgr=img, frame_idx=i, truth={"pose": pose}))
        reports.append((t, validator.step(st, roll_calib=0.)))
    return reports


def _px_perturb(pose, offset):
    return pose.replace(kp2d=(pose.kp2d_px() + offset) / pose.image_wh)


@pytest.mark.parametrize("fps", [5, 10, 15, 30])
def test_steady_ignores_occluded_joint_noise_and_normal_camera_jitter(fps):
    from coach.perception.skeletons import MEDIAPIPE33 as J

    def jitter(pose, t, rng):
        px = pose.kp2d_px()
        px += rng.normal(0, 4., px.shape)
        px[:, 0] += 2. * np.sin(t * 4.)
        vis = pose.vis.copy()
        # Far-side limb drifts and can disappear entirely, but the near side
        # remains visible. It must not hold up the setup timer.
        px[J.knee_left] += rng.normal(0, 90., 2)
        px[J.ankle_left] = np.nan
        vis[[J.knee_left, J.ankle_left]] = .1
        return pose.replace(kp2d=px / pose.image_wh, vis=vis)

    reports = motion_setup(3., fps, jitter)
    assert any(rep.ready for _, rep in reports)
    assert status(reports[-1][1], "steady").status == "pass"


def test_steady_rejects_sustained_motion_then_recovers():
    def move(pose, t, rng):
        return _px_perturb(pose, [np.sin(t * 8.) * 30. if t < 2. else 0., 0.])

    reports = motion_setup(4.5, perturb=move)
    moving = [(t, rep) for t, rep in reports if .6 <= t < 2.]
    assert sum(status(rep, "steady").status == "fail" for _, rep in moving) > len(moving) / 2
    assert not any(rep.ready for t, rep in reports if t < 2.)
    assert reports[-1][1].ready


def test_steady_rejects_slow_position_drift():
    reports = motion_setup(2., perturb=lambda p, t, r: _px_perturb(p, [42. * t, 0.]))
    assert not any(rep.ready for _, rep in reports)
    assert status(reports[-1][1], "steady").status == "fail"


def test_steady_does_not_count_time_without_camera_frames():
    reports = motion_setup(2.7, skip=[(.6, 1.55)])
    assert not any(rep.ready for t, rep in reports if 1.55 < t < 2.55)
    assert reports[-1][1].ready


def test_steady_rejects_moving_visible_limbs():
    from coach.perception.skeletons import MEDIAPIPE33 as J

    def move(pose, t, rng):
        px = pose.kp2d_px()
        px[[J.knee_right, J.ankle_right], 0] += t * 48.
        return pose.replace(kp2d=px / pose.image_wh)

    reports = motion_setup(2., perturb=move)
    assert not any(rep.ready for _, rep in reports)


def test_steady_ignores_one_frame_of_high_confidence_landmark_noise():
    from coach.perception.skeletons import MEDIAPIPE33 as J

    def glitch(pose, t, rng):
        if .7 <= t < .72:
            px = pose.kp2d_px()
            px[[J.knee_right, J.ankle_right], 0] += 45.
            return pose.replace(kp2d=px / pose.image_wh)
        return pose

    reports = motion_setup(1.4, perturb=glitch)
    assert any(rep.ready for _, rep in reports)
    assert all(status(rep, "steady").status == "pass" for _, rep in reports)
