"""特徵層（T2.1；04 §6.3）。每個特徵是一個「有名字、有單位、可回傳 None」的函式。

設計規則：
* 一律回傳 Feature(value, conf) 或 None。None = 這一幀「不知道」，下游必須處理；
  禁止 nan_to_num——那就是幽靈警告的來源。
* 2D 特徵用「穩定支線、翻滾角校正後的等比例像素座標」（FeatureContext.px）。
* 有重力方向（站立校準後）時，與鉛直/水平有關的特徵優先用 3D + 重力；否則退回 2D 並把信心打折。
* 名稱即 API：W6 知識庫的 verification.metric 必須在 FEATURE_REGISTRY 中（T6.1 測試會檢查）。
  所以名稱一旦被知識庫引用就不要改。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from coach.geometry.angles import angle_at, angle_between, fused_angle
from coach.perception.skeletons import Joints

DEG = "deg"
RATIO = "ratio"


@dataclass(frozen=True)
class Feature:
    value: float
    conf: float                    # 0–1


@dataclass(frozen=True)
class FeatureContext:
    px: np.ndarray                 # (K,2) 穩定支線、翻滾角校正後的像素座標
    vis: np.ndarray                # (K,)
    J: Joints
    kp3d: np.ndarray | None        # 穩定支線 3D（MediaPipe world）
    gravity_up: np.ndarray | None  # 站立校準鎖定的「上」（相機座標）；None = 未校準
    min_vis: float = 0.5

    def has(self, *names: str) -> bool:
        return all(getattr(self.J, n, None) is not None for n in names)

    def idx(self, name: str) -> int:
        return getattr(self.J, name)

    def conf_of(self, *names: str) -> float:
        """把一組關節的最小可見度映射到 [0,1]；低於門檻 → 0。"""
        v = min(float(self.vis[self.idx(n)]) for n in names)
        if v < self.min_vis:
            return 0.0
        return min((v - self.min_vis) / max(1.0 - self.min_vis, 1e-6) + 0.5, 1.0)

    def best_side(self, *bases: str) -> str | None:
        """回傳 'left' 或 'right'：該側這組關節的最小可見度較高（且過門檻）。側面視角用。"""
        best, best_v = None, -1.0
        for side in ("left", "right"):
            names = [f"{b}_{side}" for b in bases]
            if not self.has(*names):
                continue
            v = min(float(self.vis[self.idx(n)]) for n in names)
            if v >= self.min_vis and v > best_v:
                best, best_v = side, v
        return best

    def mid(self, base: str) -> np.ndarray:
        return (self.px[self.idx(f"{base}_left")] + self.px[self.idx(f"{base}_right")]) / 2


@dataclass(frozen=True)
class FeatureSpec:
    name: str
    unit: str
    fn: Callable[[FeatureContext], Feature | None]
    doc: str


FEATURE_REGISTRY: dict[str, FeatureSpec] = {}


def feature(name: str, unit: str, doc: str):
    def deco(fn):
        if name in FEATURE_REGISTRY:
            raise KeyError(f"feature '{name}' already registered")
        FEATURE_REGISTRY[name] = FeatureSpec(name, unit, fn, doc)
        return fn

    return deco


def compute_all(ctx: FeatureContext, names: list[str] | None = None) -> dict[str, Feature | None]:
    out: dict[str, Feature | None] = {}
    for n in names or list(FEATURE_REGISTRY):
        try:
            out[n] = FEATURE_REGISTRY[n].fn(ctx)
        except (KeyError, TypeError, ValueError, FloatingPointError):
            out[n] = None
    return out


def _f(value: float, conf: float) -> Feature | None:
    if value is None or not np.isfinite(value) or conf <= 0:
        return None
    return Feature(float(value), float(conf))


def _fused(ctx: FeatureContext, a: str, b: str, c: str) -> Feature | None:
    if not ctx.has(f"{a}_left", f"{b}_left", f"{c}_left"):
        return None
    J = ctx.J
    tri = lambda s: (getattr(J, f"{a}_{s}"), getattr(J, f"{b}_{s}"), getattr(J, f"{c}_{s}"))
    v, conf = fused_angle(ctx.px, ctx.vis, tri("left"), tri("right"), ctx.min_vis)
    return None if v is None else _f(v, conf)


# ─────────────────────────────── 關節角（FSM 主訊號） ───────────────────────────────
@feature("knee_angle", DEG, "hip-knee-ankle interior angle, L/R visibility-weighted. Squat FSM signal.")
def knee_angle(ctx: FeatureContext) -> Feature | None:
    return _fused(ctx, "hip", "knee", "ankle")


@feature("elbow_angle", DEG, "shoulder-elbow-wrist interior angle, fused. Push-up FSM signal.")
def elbow_angle(ctx: FeatureContext) -> Feature | None:
    return _fused(ctx, "shoulder", "elbow", "wrist")


@feature("hip_angle", DEG, "shoulder-hip-ankle interior angle, fused. Plank signal (180 = straight).")
def hip_angle(ctx: FeatureContext) -> Feature | None:
    return _fused(ctx, "shoulder", "hip", "ankle")


@feature("body_line_deg", DEG,
         "180 - shoulder-hip-ankle angle on the more visible side; + = hips sag below the line, "
         "- = hips pike above it (image down = gravity down after roll correction).")
def body_line_deg(ctx: FeatureContext) -> Feature | None:
    side = ctx.best_side("shoulder", "hip", "ankle")
    if side is None:
        return None
    sh, hp, an = (ctx.px[ctx.idx(f"{n}_{side}")] for n in ("shoulder", "hip", "ankle"))
    mag = 180.0 - angle_at(sh, hp, an)
    d = an - sh
    t = float(np.dot(hp - sh, d) / (np.dot(d, d) + 1e-9))
    on_line = sh + t * d
    sign = 1.0 if hp[1] > on_line[1] else -1.0
    return _f(sign * mag, ctx.conf_of(f"shoulder_{side}", f"hip_{side}", f"ankle_{side}"))


# ─────────────────────────────── 軀幹與重力 ───────────────────────────────
def _torso_vec_3d(ctx: FeatureContext) -> np.ndarray | None:
    if ctx.kp3d is None:
        return None
    J = ctx.J
    sh = (ctx.kp3d[J.shoulder_left] + ctx.kp3d[J.shoulder_right]) / 2
    hp = (ctx.kp3d[J.hip_left] + ctx.kp3d[J.hip_right]) / 2
    return sh - hp


@feature("torso_lean_deg", DEG,
         "angle between hip->shoulder and vertical (0 = upright). 3D + gravity when calibrated, "
         "else 2D image vertical (confidence x0.6).")
def torso_lean_deg(ctx: FeatureContext) -> Feature | None:
    conf = ctx.conf_of("shoulder_left", "shoulder_right", "hip_left", "hip_right")
    v3 = _torso_vec_3d(ctx)
    if v3 is not None and ctx.gravity_up is not None:
        return _f(angle_between(v3, ctx.gravity_up), conf)
    v2 = ctx.mid("shoulder") - ctx.mid("hip")
    return _f(angle_between(v2, np.array([0.0, -1.0])), conf * 0.6)


@feature("incline_deg", DEG,
         "elevation of hip->shoulder above horizontal; + = shoulders higher than hips "
         "(hands elevated). Gravity-referenced when calibrated.")
def incline_deg(ctx: FeatureContext) -> Feature | None:
    conf = ctx.conf_of("shoulder_left", "shoulder_right", "hip_left", "hip_right")
    v3 = _torso_vec_3d(ctx)
    if v3 is not None and ctx.gravity_up is not None:
        return _f(90.0 - angle_between(v3, ctx.gravity_up), conf)
    v2 = ctx.mid("shoulder") - ctx.mid("hip")
    return _f(float(np.degrees(np.arctan2(-v2[1], abs(v2[0]) + 1e-9))), conf * 0.6)


# ─────────────────────────────── 深蹲輔助 ───────────────────────────────
@feature("hip_knee_dy", RATIO,
         "(hip_y - knee_y) / thigh length on the more visible side; + = hip below knee "
         "(depth cross-check, 03 §6.2 option 3).")
def hip_knee_dy(ctx: FeatureContext) -> Feature | None:
    side = ctx.best_side("hip", "knee")
    if side is None:
        return None
    hp, kn = ctx.px[ctx.idx(f"hip_{side}")], ctx.px[ctx.idx(f"knee_{side}")]
    thigh = float(np.linalg.norm(hp - kn))
    if thigh < 1e-6:
        return None
    return _f((hp[1] - kn[1]) / thigh, ctx.conf_of(f"hip_{side}", f"knee_{side}"))


def _pair_ratio(ctx: FeatureContext, num: str, den: str) -> Feature | None:
    names = [f"{num}_left", f"{num}_right", f"{den}_left", f"{den}_right"]
    if not ctx.has(*names):
        return None
    d_num = float(np.linalg.norm(ctx.px[ctx.idx(names[0])] - ctx.px[ctx.idx(names[1])]))
    d_den = float(np.linalg.norm(ctx.px[ctx.idx(names[2])] - ctx.px[ctx.idx(names[3])]))
    if d_den < 1e-6:
        return None
    return _f(d_num / d_den, ctx.conf_of(*names))


@feature("kasr", RATIO, "knee-ankle separation ratio |kneeL-kneeR| / |ankleL-ankleR| (frontal view).")
def kasr(ctx: FeatureContext) -> Feature | None:
    return _pair_ratio(ctx, "knee", "ankle")


@feature("stance_width_ratio", RATIO, "|ankleL-ankleR| / |hipL-hipR| (frontal view).")
def stance_width_ratio(ctx: FeatureContext) -> Feature | None:
    return _pair_ratio(ctx, "ankle", "hip")


@feature("hand_width_ratio", RATIO, "|wristL-wristR| / |shoulderL-shoulderR| (frontal/overhead view).")
def hand_width_ratio(ctx: FeatureContext) -> Feature | None:
    return _pair_ratio(ctx, "wrist", "shoulder")


@feature("heel_lift", RATIO,
         "(toe_y - heel_y) / foot length on the more visible side; + = heel higher than toe. "
         "Needs a skeleton with heel/foot_index (silently None on COCO-17).")
def heel_lift(ctx: FeatureContext) -> Feature | None:
    side = ctx.best_side("heel", "foot_index")
    if side is None:
        return None
    he, to = ctx.px[ctx.idx(f"heel_{side}")], ctx.px[ctx.idx(f"foot_index_{side}")]
    foot = float(np.linalg.norm(to - he))
    if foot < 1e-6:
        return None
    return _f((to[1] - he[1]) / foot, ctx.conf_of(f"heel_{side}", f"foot_index_{side}"))


@feature("torso_len_px", "px", "2D shoulder-mid to hip-mid distance (raw; W4 round-back proxy).")
def torso_len_px(ctx: FeatureContext) -> Feature | None:
    d = float(np.linalg.norm(ctx.mid("shoulder") - ctx.mid("hip")))
    return _f(d, ctx.conf_of("shoulder_left", "shoulder_right", "hip_left", "hip_right"))


@feature("support_incline_deg", DEG,
         "elevation of the support line foot contact -> hand contact (foot_index, else ankle -> wrist); "
         "+ = hands higher than feet. 0 for a push-up with hands and feet on the floor. W3: the "
         "knowledge base's push-up incline ranges (hands elevated 12-35 deg) mean THIS, not incline_deg.")
def support_incline_deg(ctx: FeatureContext) -> Feature | None:
    side = ctx.best_side("wrist", "ankle")
    if side is None:
        return None
    foot = f"foot_index_{side}" if ctx.has(f"foot_index_{side}") and \
        ctx.vis[ctx.idx(f"foot_index_{side}")] >= ctx.min_vis else f"ankle_{side}"
    w, f = ctx.px[ctx.idx(f"wrist_{side}")], ctx.px[ctx.idx(foot)]
    d = w - f
    if float(np.linalg.norm(d)) < 1e-6:
        return None
    # 影像 y 向下 → 手比腳高 = w_y < f_y = 正值；只看水平距離的絕對值（頭朝左或朝右都一樣）
    return _f(float(np.degrees(np.arctan2(-d[1], abs(d[0]) + 1e-9))),
              ctx.conf_of(f"wrist_{side}", foot) * 0.8)
