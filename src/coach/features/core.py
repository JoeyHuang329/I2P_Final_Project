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


# ─────────────────────────────── v1 · 3D 特徵（程式碼包 A；03 §2） ───────────────────────────────
# 為什麼用 MediaPipe world 3D：兩腕距 ÷ 兩肩距在 2D 影像中會隨視角縮短（側面時接近 0），
# 3D 比值在理想情況下與視角無關；代價是 world z（深度）的雜訊。可信的視角區間由
# tools/view_sweep.py 掃描決定，寫在 knowledge/view_contract.yaml，不寫在程式裡。
VIS3D_FLOOR = 0.3   # 3D 特徵對可見度的下限：遠側肢體在側面視角本來就不清楚，但 world 座標仍可用


def _conf3d(ctx: FeatureContext, *names: str) -> float:
    v = min(float(ctx.vis[ctx.idx(n)]) for n in names)
    if v < VIS3D_FLOOR:
        return 0.0
    return float(np.clip(0.4 + 0.6 * (v - VIS3D_FLOOR) / (1.0 - VIS3D_FLOOR), 0.0, 1.0))


def _pair_ratio_3d(ctx: FeatureContext, num: str, den: str) -> Feature | None:
    names = [f"{num}_left", f"{num}_right", f"{den}_left", f"{den}_right"]
    if ctx.kp3d is None or not ctx.has(*names):
        return None
    P = ctx.kp3d
    d_num = float(np.linalg.norm(P[ctx.idx(names[0])] - P[ctx.idx(names[1])]))
    d_den = float(np.linalg.norm(P[ctx.idx(names[2])] - P[ctx.idx(names[3])]))
    if d_den < 1e-6:
        return None
    return _f(d_num / d_den, _conf3d(ctx, *names))


@feature("hand_width_ratio_3d", RATIO,
         "|wristL-wristR| / |shoulderL-shoulderR| in MediaPipe world 3D (K2 for push-ups).")
def hand_width_ratio_3d(ctx: FeatureContext) -> Feature | None:
    return _pair_ratio_3d(ctx, "wrist", "shoulder")


@feature("stance_width_ratio_3d", RATIO,
         "|ankleL-ankleR| / |shoulderL-shoulderR| in world 3D (K2 for squats). Note: the 2D "
         "stance_width_ratio divides by HIP width; this one divides by SHOULDER width (03 §2).")
def stance_width_ratio_3d(ctx: FeatureContext) -> Feature | None:
    return _pair_ratio_3d(ctx, "ankle", "shoulder")


@feature("kasr_3d", RATIO,
         "|kneeL-kneeR| / |ankleL-ankleR| in world 3D. SQ_VALGUS uses its drop relative to the "
         "standing baseline of the same set.")
def kasr_3d(ctx: FeatureContext) -> Feature | None:
    return _pair_ratio_3d(ctx, "knee", "ankle")


def _fused_3d(ctx: FeatureContext, a: str, b: str, c: str) -> Feature | None:
    if ctx.kp3d is None or not ctx.has(f"{a}_left", f"{b}_left", f"{c}_left"):
        return None
    J = ctx.J
    tri = lambda s: (getattr(J, f"{a}_{s}"), getattr(J, f"{b}_{s}"), getattr(J, f"{c}_{s}"))
    v, conf = fused_angle(ctx.kp3d, ctx.vis, tri("left"), tri("right"), VIS3D_FLOOR)
    return None if v is None else _f(v, conf)


@feature("knee_angle_3d", DEG,
         "hip-knee-ankle interior angle in world 3D, L/R visibility-weighted. View-independent "
         "alternative FSM signal for oblique squats (E2).")
def knee_angle_3d(ctx: FeatureContext) -> Feature | None:
    return _fused_3d(ctx, "hip", "knee", "ankle")


@feature("elbow_angle_3d", DEG, "shoulder-elbow-wrist interior angle in world 3D, fused.")
def elbow_angle_3d(ctx: FeatureContext) -> Feature | None:
    return _fused_3d(ctx, "shoulder", "elbow", "wrist")


def _forward_3d(ctx: FeatureContext) -> np.ndarray | None:
    from coach.geometry.frames import body_frame

    if ctx.kp3d is None:
        return None
    bf = body_frame(ctx.kp3d, ctx.J)
    return bf.forward if bf.valid else None


def _front_side(ctx: FeatureContext) -> tuple[str, float] | None:
    """分腿蹲：哪一腳在前（沿身體前方軸，踝的位置較前者）。回傳 (side, 前後距 m)。"""
    fwd = _forward_3d(ctx)
    if fwd is None:
        return None
    P, J = ctx.kp3d, ctx.J
    d = float(np.dot(P[J.ankle_left] - P[J.ankle_right], fwd))
    return ("left" if d > 0 else "right"), abs(d)


@feature("split_length_ratio", RATIO,
         "split squat: front-back ankle distance along the body's forward axis / mean leg length "
         "(hip-knee + knee-ankle), world 3D.")
def split_length_ratio(ctx: FeatureContext) -> Feature | None:
    fs = _front_side(ctx)
    if fs is None:
        return None
    P, J = ctx.kp3d, ctx.J
    legs = [float(np.linalg.norm(P[getattr(J, f"hip_{s}")] - P[getattr(J, f"knee_{s}")])
                  + np.linalg.norm(P[getattr(J, f"knee_{s}")] - P[getattr(J, f"ankle_{s}")]))
            for s in ("left", "right")]
    leg = float(np.mean(legs))
    if leg < 1e-6:
        return None
    return _f(fs[1] / leg, _conf3d(ctx, "ankle_left", "ankle_right", "hip_left", "hip_right"))


@feature("front_knee_angle", DEG,
         "split squat FSM signal: hip-knee-ankle angle (world 3D) of the leg whose ankle is in front.")
def front_knee_angle(ctx: FeatureContext) -> Feature | None:
    fs = _front_side(ctx)
    if fs is None:
        return None
    s = fs[0]
    P, J = ctx.kp3d, ctx.J
    a = angle_at(P[getattr(J, f"hip_{s}")], P[getattr(J, f"knee_{s}")], P[getattr(J, f"ankle_{s}")])
    return _f(a, _conf3d(ctx, f"hip_{s}", f"knee_{s}", f"ankle_{s}"))


@feature("knee_floor_gap", RATIO,
         "knee push-up contact check: (wrist_y - knee_y) / torso length on the more visible side "
         "(2D, roll-corrected; y down). ~0 = knee as low as the hands (on the floor); "
         "standard push-up ≈ 0.4-0.5.")
def knee_floor_gap(ctx: FeatureContext) -> Feature | None:
    side = ctx.best_side("wrist", "knee")
    if side is None:
        return None
    tl = float(np.linalg.norm(ctx.mid("shoulder") - ctx.mid("hip")))
    if tl < 1e-6:
        return None
    w, k = ctx.px[ctx.idx(f"wrist_{side}")], ctx.px[ctx.idx(f"knee_{side}")]
    return _f((w[1] - k[1]) / tl, ctx.conf_of(f"wrist_{side}", f"knee_{side}"))


@feature("body_line_knee_deg", DEG,
         "body_line_deg with the KNEE as the distal point (shoulder-hip-knee): knee push-up / knee "
         "plank, where the shins lie on the floor and the ankle is not on the body line.")
def body_line_knee_deg(ctx: FeatureContext) -> Feature | None:
    side = ctx.best_side("shoulder", "hip", "knee")
    if side is None:
        return None
    sh, hp, kn = (ctx.px[ctx.idx(f"{n}_{side}")] for n in ("shoulder", "hip", "knee"))
    mag = 180.0 - angle_at(sh, hp, kn)
    d = kn - sh
    t = float(np.dot(hp - sh, d) / (np.dot(d, d) + 1e-9))
    sign = 1.0 if hp[1] > (sh + t * d)[1] else -1.0
    return _f(sign * mag, ctx.conf_of(f"shoulder_{side}", f"hip_{side}", f"knee_{side}"))


@feature("stance_width_ratio_sh", RATIO,
         "|ankleL-ankleR| / |shoulderL-shoulderR| in 2D (roll-corrected px). Both separations lie "
         "along the body's left-right axis, so their projections shrink together: the ratio is "
         "~view-independent from frontal to ~70 deg and needs no depth estimate (view_sweep.py).")
def stance_width_ratio_sh(ctx: FeatureContext) -> Feature | None:
    return _pair_ratio(ctx, "ankle", "shoulder")


# Bodyweight extension. These signals are deliberately conservative: a hidden
# relevant joint or the wrong movement cannot be used as proof of a repetition.
def _leg_measure(ctx: FeatureContext, side: str) -> tuple[float, float, float] | None:
    names = tuple(f"{n}_{side}" for n in ("shoulder", "hip", "knee", "ankle"))
    conf = ctx.conf_of(*names)
    if conf <= 0:
        return None
    sh, hp, kn, an = (ctx.px[ctx.idx(n)] for n in names)
    if not np.isfinite([sh, hp, kn, an]).all():
        return None
    trunk = sh - hp
    # The torso must remain close to horizontal, and a lifted thigh must move
    # towards the ceiling (image-up), rather than underneath the body.
    if abs(trunk[1]) > 0.38 * np.linalg.norm(trunk) or kn[1] > hp[1] + .12 * np.linalg.norm(trunk):
        return None
    thigh = angle_at(sh, hp, kn)
    knee = angle_at(hp, kn, an)
    return (thigh, knee, conf) if np.isfinite([thigh, knee]).all() else None


def _leg_signal(ctx: FeatureContext, mode: str) -> Feature | None:
    left, right = (_leg_measure(ctx, side) for side in ("left", "right"))
    if left is None or right is None:
        return None
    a, b = left[0], right[0]
    if mode == "bent":
        if not (75 <= left[1] <= 155 and 75 <= right[1] <= 155) or abs(a-b) > 30:
            return None
        return _f(max(a, b), min(left[2], right[2]))
    if min(left[1], right[1]) < 145:
        return None
    if mode == "single":
        # One leg stays down. Alternating sides is allowed, simultaneous lifts
        # cannot satisfy the single-leg card.
        if max(a,b) < 153:
            return None
        return _f(min(a,b), min(left[2], right[2]))
    if abs(a-b) > 30:
        return None
    return _f(max(a,b), min(left[2], right[2]))


@feature("leg_raise_double", DEG, "Supine bilateral straight-leg hip angle.")
def leg_raise_double(ctx: FeatureContext) -> Feature | None:
    return _leg_signal(ctx, "double")


@feature("leg_raise_single", DEG, "Supine one-leg hip angle; other leg stays low.")
def leg_raise_single(ctx: FeatureContext) -> Feature | None:
    return _leg_signal(ctx, "single")


@feature("leg_raise_bent", DEG, "Bilateral bent-knee thigh elevation.")
def leg_raise_bent(ctx: FeatureContext) -> Feature | None:
    return _leg_signal(ctx, "bent")


def _jack_signal(ctx: FeatureContext, mode: str) -> Feature | None:
    names = tuple(f"{n}_{s}" for n in ("shoulder","hip","wrist","ankle") for s in ("left","right"))
    conf = ctx.conf_of(*names)
    if conf <= 0:
        return None
    shl, shr, hl, hr, wl, wr, al, ar = (ctx.px[ctx.idx(n)] for n in names)
    width = abs(shr[0]-shl[0])
    trunk = (shl+shr-hl-hr)/2
    if width < 5 or np.linalg.norm(trunk) < 10 or abs(trunk[0]) > .35*np.linalg.norm(trunk):
        return None
    if not np.isfinite([shl,shr,hl,hr,wl,wr,al,ar]).all():
        return None
    direction = np.sign(shr[0]-shl[0])
    leg_width = direction*(ar[0]-al[0])/width
    arm_l, arm_r = (angle_between(w-s, -trunk) for w,s in ((wl,shl),(wr,shr)))
    if not np.isfinite([arm_l,arm_r]).all():
        return None
    arm_open = min(arm_l, arm_r)
    l_out = direction*(hl[0]-al[0])/width
    r_out = direction*(ar[0]-hr[0])/width
    if mode == "cross":
        crossed = direction*(wr[0]-wl[0])/width < -.06 and leg_width < -.06
        closed = crossed
    else:
        closed = abs(leg_width) < .83 and max(arm_l,arm_r) < 35
    if mode == "step":
        opened = leg_width > 1.1 and min(abs(l_out),abs(r_out)) < .30 and max(l_out,r_out) > .62
    else:
        opened = leg_width > 1.45 and min(l_out,r_out) > .35
    if closed:
        return _f(180, conf)
    if opened and arm_open >= 125:
        return _f(30, conf)
    # This is a dimensionless tracking score, not an anatomical angle.
    # If only hands or only feet move, do not fabricate an open/closed pose.
    progress = min(1., max(0., arm_open/150), max(0., (leg_width-.5)/1.4))
    return _f(float(np.clip(155-100*progress, 70, 155)), conf)


@feature("jack_standard", "score", "Symmetric wide stance and raised arms; closed at rest.")
def jack_standard(ctx: FeatureContext) -> Feature | None:
    return _jack_signal(ctx, "standard")


@feature("jack_step", "score", "One leg remains planted while the other steps outward.")
def jack_step(ctx: FeatureContext) -> Feature | None:
    return _jack_signal(ctx, "step")


@feature("jack_cross", "score", "Crossed wrists and ankles at closure, open arms and legs at peak.")
def jack_cross(ctx: FeatureContext) -> Feature | None:
    return _jack_signal(ctx, "cross")


@feature("burpee_posture", "stage", "Posture: 0 stand, 1 hands-down crouch, 2 high plank, 3 low plank, 4 transition.")
def burpee_posture(ctx: FeatureContext) -> Feature | None:
    side = ctx.best_side("shoulder", "elbow", "wrist", "hip", "knee", "ankle")
    if side is None:
        return None
    names = tuple(f"{n}_{side}" for n in ("shoulder","elbow","wrist","hip","knee","ankle"))
    sh, el, wr, hp, kn, an = (ctx.px[ctx.idx(n)] for n in names)
    conf = ctx.conf_of(*names)
    tl = float(np.linalg.norm(sh-hp))
    if tl < 6 or not np.isfinite([sh,el,wr,hp,kn,an]).all():
        return None
    tilt = angle_between(sh-hp, np.array([0.,-1.]))
    knee = angle_at(hp,kn,an)
    hip = angle_at(sh,hp,an)
    elbow = angle_at(sh,el,wr)
    hands_down = abs(wr[1]-an[1]) < .60*tl
    if tilt < 35 and knee > 150 and hip > 145:
        return _f(0,conf)
    if knee < 130 and hands_down and tilt < 100:
        return _f(1,conf)
    if tilt > 48 and knee > 140 and hip > 140 and hands_down:
        if elbow >= 145:
            return _f(2,conf)
        if elbow <= 117:
            return _f(3,conf)
    return _f(4,conf)
