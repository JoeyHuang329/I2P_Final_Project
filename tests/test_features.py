"""特徵層（T2.1）：名稱即 API、None 語意、與合成真值比對、符號約定。"""

import numpy as np
import pytest

from coach.features import FEATURE_REGISTRY, FeatureContext, compute_all
from coach.perception.skeletons import joints
from coach.sim.rig import RigParams, render

# W4 偵測器 / W6 知識庫會引用的名稱：改名會讓下游靜默失效，所以在這裡釘住。
REQUIRED_NAMES = {"knee_angle", "elbow_angle", "hip_angle", "body_line_deg", "torso_lean_deg",
                  "incline_deg", "hip_knee_dy", "kasr", "stance_width_ratio",
                  "hand_width_ratio", "heel_lift", "torso_len_px", "support_incline_deg"}


def ctx_from(params: RigParams, **kw) -> FeatureContext:
    p = render(params)
    return FeatureContext(px=p.kp2d_px(), vis=p.vis, J=joints(p.skeleton), kp3d=p.kp3d,
                          gravity_up=kw.get("gravity_up"), min_vis=kw.get("min_vis", 0.5))


def test_registry_has_required_names_and_units():
    assert REQUIRED_NAMES <= set(FEATURE_REGISTRY)
    for spec in FEATURE_REGISTRY.values():
        assert spec.unit in {"deg", "ratio", "px", "score", "stage"}
        assert spec.doc


def test_registering_duplicate_name_fails():
    from coach.features.core import feature

    with pytest.raises(KeyError):
        feature("knee_angle", "deg", "dup")(lambda c: None)


@pytest.mark.parametrize("squat,expected", [(0.0, 180.0), (0.5, 127.5), (1.0, 75.0)])
@pytest.mark.parametrize("yaw", [90, 45])
def test_knee_angle_matches_truth(squat, expected, yaw):
    f = compute_all(ctx_from(RigParams(yaw_deg=yaw, squat=squat)))["knee_angle"]
    assert f is not None
    # 45° 時 2D 投影會壓縮角度；這正是視角合約存在的理由，這裡只要求側面準
    tol = 3 if yaw == 90 else 30
    assert f.value == pytest.approx(expected, abs=tol)
    assert 0 < f.conf <= 1


def test_all_features_return_feature_or_none():
    out = compute_all(ctx_from(RigParams(yaw_deg=90, squat=0.6)))
    for name, f in out.items():
        assert f is None or (np.isfinite(f.value) and 0 < f.conf <= 1), name


def test_invisible_joints_give_none_not_zero():
    """關鍵點看不見 → None（不是 0、不是 NaN）：幽靈警告的根源就是 nan_to_num。"""
    p = render(RigParams(yaw_deg=90))
    vis = np.full_like(p.vis, 0.1)
    ctx = FeatureContext(px=p.kp2d_px(), vis=vis, J=joints(p.skeleton), kp3d=p.kp3d,
                         gravity_up=None)
    out = compute_all(ctx)
    for name in ("knee_angle", "elbow_angle", "body_line_deg", "hip_knee_dy", "heel_lift"):
        assert out[name] is None, name


def test_coco17_has_no_heel_feature():
    """COCO-17 沒有腳跟/腳尖：heel_lift 靜默回 None，其他照常。"""
    J = joints("coco17")
    k = max(v for v in J.__dict__.values() if isinstance(v, int)) + 1
    rng = np.random.default_rng(0)
    ctx = FeatureContext(px=rng.uniform(100, 600, (k, 2)), vis=np.ones(k), J=J, kp3d=None,
                         gravity_up=None)
    out = compute_all(ctx)
    assert out["heel_lift"] is None
    assert out["knee_angle"] is not None


def _line_ctx(hip_dy: float) -> FeatureContext:
    """手工擺一個側面平板：肩 (100,300)、踝 (700,300)、髖在 (400, 300+hip_dy)。影像 y 向下。"""
    J = joints("mediapipe33")
    px = np.zeros((33, 2))
    for side in ("left", "right"):
        px[getattr(J, f"shoulder_{side}")] = (100, 300)
        px[getattr(J, f"hip_{side}")] = (400, 300 + hip_dy)
        px[getattr(J, f"ankle_{side}")] = (700, 300)
    return FeatureContext(px=px, vis=np.ones(33), J=J, kp3d=None, gravity_up=None)


def test_body_line_sign_convention():
    sag = compute_all(_line_ctx(+40))["body_line_deg"].value
    pike = compute_all(_line_ctx(-40))["body_line_deg"].value
    straight = compute_all(_line_ctx(0))["body_line_deg"].value
    assert sag > 10 and pike < -10
    assert abs(straight) < 1e-6


def test_torso_lean_increases_with_squat_depth():
    up = compute_all(ctx_from(RigParams(yaw_deg=90, squat=0.0)))["torso_lean_deg"].value
    down = compute_all(ctx_from(RigParams(yaw_deg=90, squat=1.0)))["torso_lean_deg"].value
    assert up < 5 and down > up + 20


def test_torso_lean_uses_gravity_when_calibrated():
    g = np.array([0.0, -1.0, 0.0])           # MediaPipe world：y 向下 → 「上」= −y
    f3 = compute_all(ctx_from(RigParams(yaw_deg=90, squat=1.0), gravity_up=g))["torso_lean_deg"]
    f2 = compute_all(ctx_from(RigParams(yaw_deg=90, squat=1.0)))["torso_lean_deg"]
    assert f3.conf > f2.conf                 # 未校準 → 信心打折
    assert f3.value == pytest.approx(0.40 * 105, abs=3)   # rig：軀幹前傾 = 0.4 × 膝屈曲


def test_hip_knee_dy_crosses_zero_at_parallel():
    standing = compute_all(ctx_from(RigParams(yaw_deg=90, squat=0.0)))["hip_knee_dy"].value
    deep = compute_all(ctx_from(RigParams(yaw_deg=90, squat=1.0)))["hip_knee_dy"].value
    assert standing < -0.9                   # 站直：髖在膝上方一個大腿長
    assert deep > standing + 0.5


def test_heel_lift_flat_foot_near_zero():
    f = compute_all(ctx_from(RigParams(yaw_deg=90)))["heel_lift"]
    assert f is not None and abs(f.value) < 0.15


def test_frontal_ratios():
    out = compute_all(ctx_from(RigParams(yaw_deg=0)))
    assert out["kasr"].value == pytest.approx(1.0, abs=0.1)
    assert out["stance_width_ratio"].value == pytest.approx(1.0, abs=0.1)


def test_support_incline_zero_on_floor_and_positive_when_hands_raised():
    """W3 發現：incline_deg（髖→肩）在標準伏地挺身頂端約 20°，知識庫的「手撐高 12–35°」指的是支撐線。"""
    floor = compute_all(ctx_from(RigParams(yaw_deg=90, pose="pushup", distance_m=2.2)))
    assert abs(floor["support_incline_deg"].value) < 4
    assert floor["incline_deg"].value > 12          # 這就是不能拿 incline_deg 驗證處方的原因


@pytest.mark.parametrize("pose,depth", [("pushup", 0.0), ("pushup", 1.0), ("plank", 0.0)])
def test_prone_poses_produce_expected_signals(pose, depth):
    out = compute_all(ctx_from(RigParams(yaw_deg=90, pose=pose, depth=depth, distance_m=2.2)))
    assert abs(out["body_line_deg"].value) < 1
    elbow = out["elbow_angle"].value
    if pose == "plank":
        assert 80 < elbow < 100
    elif depth == 0:
        assert elbow > 170
    else:
        assert elbow < 75


@pytest.mark.parametrize("sag", [12.0, -10.0])
def test_plank_body_line_matches_truth(sag):
    out = compute_all(ctx_from(RigParams(yaw_deg=90, pose="plank", sag_deg=sag, distance_m=2.2)))
    assert out["body_line_deg"].value == pytest.approx(sag, abs=0.5)
