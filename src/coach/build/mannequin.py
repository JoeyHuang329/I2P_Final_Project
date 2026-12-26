"""示範人偶（03 §5.4；D7 的 MVP 版）：用 sim/rig.py 依卡片的 demo 參數產生 2 秒循環 → 膠囊人偶 GIF。

同一份 rig 參數同時用於：示範動畫、合成測試資料、處方驗證的真值測試——示範與驗證不可能不一致（原則 11）。
例外都只影響圖，不動 rig（改了合成測試資料與 golden 會跟著變）：DRAWN 的姿勢 rig 沒有；開合踏步的腳在 rig 裡是懸空的。
最終規劃（W9 T9.1）改用自錄的 world landmarks 驅動同一個渲染器。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.sim.rig import RigParams, _pose_points

W, H = 360, 270
FRAMES, MS = 20, 100                       # 20 幀 × 100 ms = 2 秒
NEAR, FAR, HEAD = (58, 63, 71), (160, 166, 174), (58, 63, 71)
PROP, FLOOR, ARROW = (205, 170, 125), (190, 190, 190), (215, 38, 61)
# 投影角（度）：0 = 正側面；越大越看得到左右寬度（深蹲站距、窄距手距）
VIEW_ANGLE = {"squat": 50.0, "pushup": 0.0, "plank": 0.0, "burpee": 10.0, "leg_raise": 28.0, "jack": 88.0}
VIEW_ANGLE_CARD = {"pu_narrow": 40.0, "sq_split": 12.0, "lr_single": 35.0, "jj_cross": 80.0}


# rig 沒有的姿勢，直接畫：(x, y) 公尺，地面 y = 0，頭在 +x。左右不同時寫成 (左, 右)。
_KNEEL = {"hip": (-.47, .52), "knee": (-.49, .06), "ankle": (-.91, .06), "heel": (-.95, .10), "foot_index": (-.99, .02)}
_LEGS = {"hip": (-.51, .22), "knee": (-.95, .15), "ankle": (-1.38, .09), "heel": (-1.43, .12), "foot_index": (-1.34, .02)}
DRAWN = {
    "pl_knee": {"shoulder": (0, .31), "elbow": (0, .03), "wrist": (.25, .04), "ear": (.21, .37), "hip": (-.50, .18),
                "knee": (-.94, .06), "ankle": (-1.36, .08), "heel": (-1.40, .12), "foot_index": (-1.45, .03)},
    "pl_side": {"shoulder": ((0, .32), (-.03, .40)), "elbow": ((0, .03), (-.20, .62)), "wrist": ((.18, .03), (-.46, .38)),
                "hip": ((-.51, .23), (-.52, .31)), "knee": ((-.95, .14), (-.95, .20)), "ankle": ((-1.38, .06), (-1.38, .13)),
                "heel": ((-1.40, .03), (-1.40, .11)), "foot_index": ((-1.46, .06), (-1.46, .13)), "ear": (.20, .46)},
    "pl_long": _LEGS | {"shoulder": (0, .27), "elbow": (.26, .03), "wrist": (.51, .04), "ear": (.21, .31)},
}
READY = {                      # 準備姿勢：棒式先跪著，不要讓人以為要提早硬撐
    "pl_knee": _KNEEL | {"shoulder": (0, .31), "elbow": (0, .03), "wrist": (.25, .04), "ear": (.20, .25)},
    "pl_long": _KNEEL | {"shoulder": (0, .27), "elbow": (.26, .03), "wrist": (.51, .04), "ear": (.20, .22)},
    "pl_side": {"shoulder": ((0, .32), (-.04, .40)), "elbow": ((0, .03), (-.28, .50)), "wrist": ((.18, .03), (-.50, .27)),
                "hip": ((-.49, .10), (-.50, .18)), "knee": ((-.94, .06), (-.94, .13)), "ankle": ((-1.37, .05), (-1.37, .12)),
                "heel": ((-1.39, .03), (-1.39, .10)), "foot_index": ((-1.45, .05), (-1.45, .12)), "ear": (.18, .52)},
}
READY["pl_std"] = READY["pl_knee"]


def _drawn(shape: dict) -> np.ndarray:
    P = np.zeros((33, 3))
    for name, xy in shape.items():
        pair = xy if isinstance(xy[0], tuple) else (xy, xy)
        for side, (x, y), z in zip(("left", "right"), pair, (-.1, .1), strict=True):
            P[getattr(J, f"{name}_{side}")] = (x, y, z)
    return P


def _feet_down(P: np.ndarray) -> np.ndarray:
    """開合踏步：踏出去的腳要踩到地。骨盆降低，支撐腿（原地那隻）微彎；左右腳同高時不變。"""
    low = min(("left", "right"), key=lambda s: P[getattr(J, f"ankle_{s}"), 1])
    drop = abs(P[J.ankle_left, 1] - P[J.ankle_right, 1])
    Q = P - [0, drop, 0]
    for n in ("ankle", "heel", "foot_index"):
        Q[getattr(J, f"{n}_{low}")] = P[getattr(J, f"{n}_{low}")]
    Q[getattr(J, f"knee_{low}"), 1] += drop / 2
    return Q


def _params(spec, phase: float) -> RigParams:
    rig = {k: v for k, v in spec.rig_params().items() if k not in ("yaw_deg", "distance_m")}
    p = replace(RigParams(), **rig)
    depth = float(spec.demo.get("depths", [1.0])[0])
    x = depth * (0.5 - 0.5 * np.cos(2 * np.pi * phase))
    if p.pose in ("leg_raise", "jack", "burpee"):
        return replace(p, depth=depth if p.pose == "burpee" else x, cycle=phase)
    if p.pose == "pushup":
        return replace(p, depth=x)
    if p.pose == "stand":
        return replace(p, squat=x)
    return p


def _project(P: np.ndarray, a_deg: float) -> np.ndarray:
    a = np.radians(a_deg)
    return np.stack([P[:, 0] * np.cos(a) + P[:, 2] * np.sin(a), P[:, 1]], axis=1)


def _anchor(spec, P: np.ndarray) -> np.ndarray:
    """地面接觸點：rig 的座標以髖為原點，做動作時髖會動；以接觸點對齊才不會「整個人飄」。"""
    if spec.exercise in ("burpee", "jack", "leg_raise"):
        return np.zeros(3)
    names = ("knee",) if spec.demo.get("support") == "knees" else \
        ("foot_index",) if spec.exercise in ("pushup", "plank") else ("ankle",)
    return np.mean([P[getattr(J, f"{n}_{s}")] for n in names for s in ("left", "right")], axis=0)


def frames_points(spec) -> tuple[list[np.ndarray], float]:
    if spec.id in DRAWN:
        return [_drawn(DRAWN[spec.id])], 0.0
    a = VIEW_ANGLE_CARD.get(spec.id, VIEW_ANGLE.get(spec.exercise, 0.0))
    n = 1 if spec.exercise == "plank" else FRAMES
    raw = [_pose_points(_params(spec, i / n)) for i in range(n)]
    if spec.demo.get("jack_mode") == "step":
        raw = [_feet_down(P) for P in raw]
    a0 = _anchor(spec, raw[0])
    return [P - _anchor(spec, P) + a0 for P in raw], a


SEGMENTS = [("shoulder", "elbow"), ("elbow", "wrist"), ("hip", "knee"), ("knee", "ankle"),
            ("ankle", "foot_index")]


def render(spec, ready: bool = False) -> list[Image.Image]:
    """示範動畫的每一幀；ready=True 時只有一張準備姿勢（比例與動畫相同，棒式另外畫）。"""
    pts3, a = frames_points(spec)
    if ready and spec.id in READY:
        pts3, a = [_drawn(READY[spec.id])], 0.0
    floor_y = min(min(P[getattr(J, f"{n}_{s}"), 1] for n in ("foot_index", "heel", "knee")
                      for s in ("left", "right")) for P in pts3) - 0.02
    pts = [_project(P, a) for P in pts3]
    ca = float(np.cos(np.radians(a)))
    props = [{"pts": [(x * ca, y) for x, y in pr["pts"]]} for pr in _props(spec, pts3, floor_y)]
    allxy = np.concatenate(pts + [np.array(p["pts"]) for p in props] + [[[0, floor_y]]])
    lo, hi = allxy.min(0), allxy.max(0)
    span = max((hi[0] - lo[0]) / (W * 0.82), (hi[1] - lo[1]) / (H * 0.78))
    cx, cy = (lo + hi) / 2

    def px(xy):
        return (W / 2 + (xy[0] - cx) / span, H / 2 - (xy[1] - cy) / span)

    lw = max(int(0.075 / span), 4)
    # 看得到正面的動作，左右一樣近：同色。側面的動作，遠的那側畫淡
    far = NEAR if spec.exercise == "jack" or spec.id == "pl_side" else FAR
    out = []
    for i, P2 in enumerate(pts[:1] if ready else pts):
        img = Image.new("RGB", (W, H), (255, 255, 255))
        d = ImageDraw.Draw(img)
        fy = px((0, floor_y))[1]
        d.line([(10, fy), (W - 10, fy)], fill=FLOOR, width=3)
        for pr in props:
            d.polygon([px(q) for q in pr["pts"]], fill=PROP)
        for side, col, w in (("left", far, lw - 1 if far == FAR else lw), ("right", NEAR, lw)):
            for a_, b_ in SEGMENTS:
                p0, p1 = px(P2[getattr(J, f"{a_}_{side}")]), px(P2[getattr(J, f"{b_}_{side}")])
                d.line([p0, p1], fill=col, width=w)
                for q in (p0, p1):
                    d.ellipse([q[0] - w / 2, q[1] - w / 2, q[0] + w / 2, q[1] + w / 2], fill=col)
        sh = (P2[J.shoulder_left] + P2[J.shoulder_right]) / 2
        hp = (P2[J.hip_left] + P2[J.hip_right]) / 2
        d.line([px(sh), px(hp)], fill=NEAR, width=int(lw * 1.8))
        for q in (px(sh), px(hp)):
            r = lw * 0.9
            d.ellipse([q[0] - r, q[1] - r, q[0] + r, q[1] + r], fill=NEAR)
        head = (P2[J.ear_left] + P2[J.ear_right]) / 2
        hq, r = px(head), 0.11 / span
        d.ellipse([hq[0] - r, hq[1] - r, hq[0] + r, hq[1] + r], fill=HEAD)
        if spec.demo.get("jack_mode") == "step" and .2 <= i / len(pts) <= .55:       # 往旁邊踏，不是往前抬
            x0, x1 = px((0, 0))[0], px(P2[J.ankle_left])[0]
            y, sign = fy + 15, np.sign(x1 - x0)
            d.line([(x0, y), (x1, y)], fill=ARROW, width=5)
            d.polygon([(x1 + 12 * sign, y), (x1, y - 8), (x1, y + 8)], fill=ARROW)
        out.append(img)
    return out


def _props(spec, frames: list[np.ndarray], floor_y: float) -> list[dict]:
    """椅子、牆、墊高物的簡單幾何（rig 座標：X = 前、Y = 上；投影時 Z = 0）。"""
    P = frames[0]
    sup = spec.demo.get("support")
    wr = (P[J.wrist_left] + P[J.wrist_right]) / 2
    out = []
    if sup == "chair":
        top = wr[1] - 0.03
        out.append({"pts": [(wr[0] - 0.05, top), (wr[0] + 0.40, top), (wr[0] + 0.40, top - 0.04),
                            (wr[0] - 0.05, top - 0.04)]})
        for x in (wr[0] - 0.02, wr[0] + 0.36):
            out.append({"pts": [(x, top - 0.04), (x + 0.04, top - 0.04), (x + 0.04, floor_y),
                                (x, floor_y)]})
    elif sup == "wall":
        x = wr[0] + 0.03
        out.append({"pts": [(x, floor_y), (x + 0.08, floor_y), (x + 0.08, floor_y + 2.0),
                            (x, floor_y + 2.0)]})
    elif sup == "box":
        an = (P[J.foot_index_left] + P[J.foot_index_right]) / 2
        out.append({"pts": [(an[0] - 0.30, an[1] - 0.02), (an[0] + 0.10, an[1] - 0.02),
                            (an[0] + 0.10, floor_y), (an[0] - 0.30, floor_y)]})
    elif spec.id == "sq_chair":
        P_bot = frames[len(frames) // 2]
        hp = (P_bot[J.hip_left] + P_bot[J.hip_right]) / 2
        top = hp[1] - 0.06
        out.append({"pts": [(hp[0] - 0.40, top), (hp[0] + 0.02, top), (hp[0] + 0.02, top - 0.05),
                            (hp[0] - 0.40, top - 0.05)]})
        for x in (hp[0] - 0.38, hp[0] - 0.04):
            out.append({"pts": [(x, top - 0.05), (x + 0.04, top - 0.05), (x + 0.04, floor_y),
                                (x, floor_y)]})
    return out


def build(catalog, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for spec in catalog.values():
        frames = render(spec)
        p = out_dir / f"{spec.id}.gif"
        frames[0].save(p, save_all=True, append_images=frames[1:], duration=round(1000 * spec.demo["period_s"] / len(frames))
                       if spec.exercise in ("burpee", "leg_raise", "jack") else MS, loop=0,
                       optimize=True, disposal=2)
        peak = {"bu_std": .90, "bu_no_jump": .40, "bu_pushup": .45,
                "lr_double": .5, "lr_single": .5, "lr_bent": .5,
                "jj_std": .5, "jj_step": .5}.get(spec.id, 0)
        frames[min(len(frames)-1, int(peak*len(frames)))].save(out_dir / f"{spec.id}.png", optimize=True)   # 靜態版（砍除順序 2 的退路）
        render(spec, ready=True)[0].save(out_dir / f"{spec.id}_ready.png", optimize=True)
        out += [p, out_dir / f"{spec.id}.png", out_dir / f"{spec.id}_ready.png"]
    return out
