"""示範人偶（03 §5.4；D7 的 MVP 版）：用 sim/rig.py 依卡片的 demo 參數產生 2 秒循環 → 膠囊人偶 GIF。

同一份 rig 參數同時用於：示範動畫、合成測試資料、處方驗證的真值測試——示範與驗證不可能不一致（原則 11）。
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
PROP, FLOOR = (205, 170, 125), (190, 190, 190)
# 投影角（度）：0 = 正側面；越大越看得到左右寬度（深蹲站距、窄距手距）
VIEW_ANGLE = {"squat": 50.0, "pushup": 0.0, "plank": 0.0, "burpee": 10.0, "leg_raise": 28.0, "jack": 88.0}
VIEW_ANGLE_CARD = {"pu_narrow": 40.0, "sq_split": 12.0, "pl_side": 70.0, "lr_single": 35.0, "jj_cross": 80.0}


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
    a = VIEW_ANGLE_CARD.get(spec.id, VIEW_ANGLE.get(spec.exercise, 0.0))
    n = 1 if spec.exercise == "plank" else FRAMES
    raw = [_pose_points(_params(spec, i / n)) for i in range(n)]
    a0 = _anchor(spec, raw[0])
    return [P - _anchor(spec, P) + a0 for P in raw], a


SEGMENTS = [("shoulder", "elbow"), ("elbow", "wrist"), ("hip", "knee"), ("knee", "ankle"),
            ("ankle", "foot_index")]


def render(spec) -> list[Image.Image]:
    pts3, a = frames_points(spec)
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
    out = []
    for P2 in pts:
        img = Image.new("RGB", (W, H), (255, 255, 255))
        d = ImageDraw.Draw(img)
        fy = px((0, floor_y))[1]
        d.line([(10, fy), (W - 10, fy)], fill=FLOOR, width=3)
        for pr in props:
            d.polygon([px(q) for q in pr["pts"]], fill=PROP)
        for side, col, w in (("left", FAR, lw - 1), ("right", NEAR, lw)):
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
        out += [p, out_dir / f"{spec.id}.png"]
    return out
