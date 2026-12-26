"""v1 新特徵（程式碼包 A）：在無雜訊的合成骨架上，3D／2D 比值與角度要等於已知真值。"""

import numpy as np
import pytest

from coach.features.core import FeatureContext, compute_all
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.sim.rig import RigParams, render


def feats(**kw):
    f = render(RigParams(**kw))
    ctx = FeatureContext(px=f.kp2d_px(), vis=f.vis, J=J, kp3d=f.kp3d,
                         gravity_up=np.array([0.0, -1.0, 0.0]))
    return {k: (None if v is None else v.value) for k, v in compute_all(ctx).items()}


@pytest.mark.parametrize("yaw", [0, 30, 55, 90])
def test_hand_width_ratio_3d_is_view_independent(yaw):
    f = feats(pose="pushup", hand_width_ratio=0.6, yaw_deg=yaw, distance_m=2.3)
    assert f["hand_width_ratio_3d"] == pytest.approx(0.6, abs=1e-6)


@pytest.mark.parametrize("r", [0.6, 1.1, 1.7])
def test_stance_ratios(r):
    f = feats(stance_width_ratio=r, yaw_deg=0)
    assert f["stance_width_ratio_3d"] == pytest.approx(r, abs=1e-6)
    assert f["stance_width_ratio_sh"] == pytest.approx(r, abs=0.03)     # 2D：透視造成的小偏差


def test_2d_width_ratio_survives_oblique_view():
    """兩個距離都在身體左右軸上 → 2D 比值在 45° 仍接近真值（視角合約 K2 的依據）。"""
    f = feats(stance_width_ratio=1.1, yaw_deg=45)
    assert f["stance_width_ratio_sh"] == pytest.approx(1.1, abs=0.05)


def test_valgus_injection_drops_kasr():
    base = feats(stance_width_ratio=1.1, squat=0.8, yaw_deg=0)["kasr"]
    vg = feats(stance_width_ratio=1.1, squat=0.8, valgus=0.35, yaw_deg=0)["kasr"]
    assert 1 - vg / base == pytest.approx(0.35, abs=0.03)


def test_knee_pushup_body_line():
    f = feats(pose="pushup", support="knees", yaw_deg=90, distance_m=2.3)
    assert abs(f["body_line_knee_deg"]) < 1.0           # 膝→肩打直
    assert f["body_line_deg"] > 10                      # 肩–髖–踝不適用（脛骨貼地）
    assert f["knee_floor_gap"] < 0.25
    assert feats(pose="pushup", yaw_deg=90, distance_m=2.3)["knee_floor_gap"] > 0.35


def test_knee_pushup_sag_is_measured():
    f = feats(pose="pushup", support="knees", sag_deg=15, yaw_deg=90, distance_m=2.3)
    assert f["body_line_knee_deg"] == pytest.approx(15, abs=0.5)


def test_split_squat_features():
    f = feats(split_ratio=1.0, squat=1.0, yaw_deg=90)
    assert f["split_length_ratio"] == pytest.approx(1.0, abs=0.02)
    assert f["front_knee_angle"] == pytest.approx(90, abs=1.0)


def test_legacy_rig_unchanged():
    """W3 的參數組合走原本的程式路徑（黃金錄檔的真值不能變）。"""
    f = feats(pose="pushup", yaw_deg=90, distance_m=2.2)
    assert f["support_incline_deg"] == pytest.approx(-0.6, abs=0.5)
    assert f["hand_width_ratio_3d"] == pytest.approx(0.21 / 0.19, abs=1e-6)
