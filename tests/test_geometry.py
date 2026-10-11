"""幾何的真值測試（合成測試台）。這些測試在計畫書裡原本只能「站在鏡頭前目測」。"""

import numpy as np
import pytest

from coach.geometry.angles import angle_at, fused_angle, rotate2d
from coach.geometry.calibration import (
    CalibrationError,
    GravityModel,
    StandingCalibrator,
    image_roll_deg,
)
from coach.geometry.frames import body_frame, facing_azimuth_deg
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.sim.rig import RigParams, render


def test_angle_basics():
    assert angle_at(np.array([1, 0]), np.zeros(2), np.array([0, 1])) == pytest.approx(90)
    assert np.isnan(angle_at(np.zeros(2), np.zeros(2), np.array([0, 1])))


def test_fused_angle_refuses_when_both_sides_invisible():
    kp = np.zeros((33, 2))
    vis = np.full(33, 0.3)
    a, c = fused_angle(kp, vis, (23, 25, 27), (24, 26, 28), min_vis=0.5)
    assert a is None and c == 0.0


@pytest.mark.parametrize("yaw", [-170, -90, -30, 0, 30, 90, 150])
@pytest.mark.parametrize("squat", [0.0, 0.8])
def test_body_frame_is_right_handed_orthonormal(yaw, squat):
    p = render(RigParams(yaw_deg=yaw, squat=squat, roll_deg=5))
    bf = body_frame(p.kp3d, J)
    assert bf.valid
    np.testing.assert_allclose(bf.R @ bf.R.T, np.eye(3), atol=1e-9)
    assert np.linalg.det(bf.R) == pytest.approx(1.0)


def test_forward_axis_points_at_camera_when_facing_it():
    """守住計畫書 T1.4 註解的錯誤：cross(右, 上) 是『後』不是『前』。"""
    p = render(RigParams(yaw_deg=0))
    bf = body_frame(p.kp3d, J)
    assert bf.forward[2] < -0.99          # 相機座標 z 指向遠方，面向相機 = −z
    assert bf.right[0] < -0.99            # 受試者的右側出現在畫面左邊


@pytest.mark.parametrize("yaw", range(-180, 180, 20))
def test_facing_azimuth_recovers_yaw(yaw):
    p = render(RigParams(yaw_deg=yaw))
    phi = facing_azimuth_deg(body_frame(p.kp3d, J))
    assert abs((phi - yaw + 180) % 360 - 180) < 0.5


def test_facing_azimuth_with_gravity_survives_roll_and_squat():
    cal = StandingCalibrator()
    for i in range(30):
        cal.add(render(RigParams(roll_deg=8), t=i / 30))
    g = np.asarray(cal.finish().gravity_up)
    for yaw in (-120, -45, 0, 45, 120):
        p = render(RigParams(yaw_deg=yaw, roll_deg=8, squat=1.0))
        phi = facing_azimuth_deg(body_frame(p.kp3d, J), g)
        assert abs((phi - yaw + 180) % 360 - 180) < 1.0


@pytest.mark.parametrize("roll", [-10, -3, 0, 4, 12])
def test_roll_estimate_and_correction(roll):
    p = render(RigParams(roll_deg=roll))
    assert image_roll_deg(p.kp2d_px(), J) == pytest.approx(roll, abs=0.6)
    cal = StandingCalibrator(max_torso_tilt_deg=15)
    for i in range(25):
        cal.add(render(RigParams(roll_deg=roll), t=i / 30))
    c = cal.finish()
    upright = render(RigParams(roll_deg=0)).kp2d_px()
    np.testing.assert_allclose(c.correct_roll(p.kp2d_px()), upright, atol=1.0)


def test_gravity_is_locked():
    g = GravityModel(up=np.array([0, -1.0, 0]))
    with pytest.raises(RuntimeError):
        g.update(np.array([1.0, 0, 0]))
    assert g.tilt_from_vertical_deg(np.array([0, -1.0, 0])) == pytest.approx(0)
    assert g.elevation_deg(np.array([1.0, 0, 0])) == pytest.approx(0)


def test_calibration_rejects_side_standing():
    cal = StandingCalibrator()
    for i in range(30):
        cal.add(render(RigParams(yaw_deg=80), t=i / 30))
    with pytest.raises(CalibrationError) as e:
        cal.finish()
    assert e.value.reason == "not_facing_camera"


def test_calibration_rejects_tilted_camera():
    cal = StandingCalibrator(max_torso_tilt_deg=15)
    for i in range(30):
        cal.add(render(RigParams(roll_deg=25), t=i / 30))
    with pytest.raises(CalibrationError) as e:
        cal.finish()
    assert e.value.reason == "not_upright"


def test_aspect_ratio_matters():
    """正規化座標直接算角度是錯的；kp2d_px() 才是對的。"""
    from coach.perception.types import PoseFrame

    kp = np.zeros((33, 2))
    kp[0] = [0.5, 0.5]
    kp[1] = [0.5 + 0.1, 0.5]                       # 水平 128 px
    kp[2] = [0.5 + 0.1, 0.5 - 0.1 * 1280 / 720]    # 往上 128 px → 像素空間 45°
    pf = PoseFrame(ts=0, kp2d=kp, vis=np.ones(33), skeleton="mediapipe33", ok=True,
                   image_wh=(1280, 720))
    px = pf.kp2d_px()
    assert angle_at(px[2], px[0], px[1]) == pytest.approx(45, abs=0.01)
    assert angle_at(kp[2], kp[0], kp[1]) == pytest.approx(60.6, abs=0.2)   # 錯誤示範


def test_rotate2d_is_clockwise_on_screen():
    out = rotate2d(np.array([[1.0, 0.0]]), 90, np.zeros(2))
    np.testing.assert_allclose(out, [[0.0, 1.0]], atol=1e-12)   # y 向下 → 畫面上往下 = 順時針
