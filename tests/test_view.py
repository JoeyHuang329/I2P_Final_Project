"""方位角估計：符號約定、精度（W1 驗收「±10°」的離線版本）、無校準時的退化行為。"""

import numpy as np
import pytest

from coach.geometry.calibration import StandingCalibrator
from coach.geometry.view import estimate_view, fold_to_90
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.sim.rig import RigParams, render


@pytest.fixture(scope="module")
def calib():
    rng = np.random.default_rng(1)
    cal = StandingCalibrator()
    for i in range(60):
        cal.add(render(RigParams(roll_deg=4), t=i / 30, rng=rng, noise_px=1.5, noise_z_m=0.02))
    return cal.finish()


def _err(a, b):
    return abs((a - b + 180) % 360 - 180)


@pytest.mark.parametrize("yaw", [0, 15, 30, 45, 60, 75, 90, -45, -90, 135, 180])
def test_standing_azimuth_within_10deg_with_noise(calib, yaw):
    rng = np.random.default_rng(yaw + 1000)
    errs = []
    for _ in range(20):
        p = render(RigParams(yaw_deg=yaw, roll_deg=4), rng=rng, noise_px=1.5, noise_z_m=0.02)
        v = estimate_view(calib.correct_roll(p.kp2d_px()), p.kp3d, J,
                          calib.shoulder_torso_ratio, gravity_up=np.asarray(calib.gravity_up))
        errs.append(_err(v.phi, yaw))
    assert np.median(errs) < 10, errs


def test_sign_convention_plus90_means_forward_to_image_right(calib):
    p = render(RigParams(yaw_deg=90))
    v = estimate_view(calib.correct_roll(p.kp2d_px()), p.kp3d, J, calib.shoulder_torso_ratio)
    assert v.phi > 80
    nose_x = p.kp2d_px()[J.nose][0]
    hip_x = (p.kp2d_px()[J.hip_left][0] + p.kp2d_px()[J.hip_right][0]) / 2
    assert nose_x > hip_x          # 鼻子在畫面右側 → 面向畫面右側


def test_without_3d_uses_method_c_sign(calib):
    p = render(RigParams(yaw_deg=-60))
    v = estimate_view(calib.correct_roll(p.kp2d_px()), None, J, calib.shoulder_torso_ratio)
    assert v.phi == pytest.approx(-60, abs=5)
    assert v.conf < 0.7            # 單一方法 → 信心打折


def test_uncalibrated_has_lower_confidence():
    p = render(RigParams(yaw_deg=45))
    v = estimate_view(p.kp2d_px(), p.kp3d, J, None)
    assert not v.calibrated and v.conf <= 0.6


def test_fold():
    assert fold_to_90(-150) == pytest.approx(30)
    assert fold_to_90(60) == pytest.approx(60)
