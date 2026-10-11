"""站立校準：翻滾角、重力方向、參考肩寬比（計畫 T1.5、T1.6；04 §3.3、§4.3）。

⚠ 重力估計「必須在站立階段完成並鎖定」，絕不可在動作中更新。
  它的假設是「站立時軀幹長軸 ≈ 鉛直」；伏地挺身與棒式時身體是水平的，
  若在動作中更新，重力向量會被拉成水平，之後所有 incline / torso_lean 全錯，
  而且錯得很平滑、很難看出來。GravityModel 一旦 lock 就不接受更新（會丟例外）。

校準輸出（Calibration）在 W1 只存在記憶體與 data/calib/*.json；W4 會寫進 users/<uid>.yaml。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from coach.geometry.angles import angle_between, rotate2d, unit
from coach.geometry.frames import body_frame, facing_azimuth_deg
from coach.geometry.scale import torso_length
from coach.perception.skeletons import Joints, joints
from coach.perception.types import PoseFrame

# 族群平均肩寬/軀幹長比的粗略預設值（無校準時使用，信心打折）
DEFAULT_SHOULDER_TORSO_RATIO = 0.72


class CalibrationError(RuntimeError):
    """reason 為機器可讀代碼，UI 端再翻成 i18n 文字。"""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def image_roll_deg(kp_px: np.ndarray, J: Joints) -> float:
    """站立時軀幹在畫面中偏離鉛直的角度；正值 = 肩在髖的右側（畫面上順時針傾斜）。"""
    sh = (kp_px[J.shoulder_left] + kp_px[J.shoulder_right]) / 2.0
    hp = (kp_px[J.hip_left] + kp_px[J.hip_right]) / 2.0
    v = sh - hp
    return float(np.degrees(np.arctan2(v[0], -v[1])))


def shoulder_torso_ratio_2d(kp_px: np.ndarray, J: Joints) -> float:
    """肩寬在「垂直於 2D 軀幹軸」方向上的投影 ÷ 2D 軀幹長。

    只取垂直分量，而不是兩肩的歐氏距離：相機在髖高、距離 2–3 m 時，
    側面視角下遠側肩膀因透視會「往畫面中心掉」十幾到二十幾 px，
    歐氏距離會把這段縱向差當成肩寬，讓 90° 被估成約 80°（合成測試台實測）。
    取垂直於軀幹軸的分量同時對翻滾角免疫。

    限制：假設軀幹大致直立於影像中；正面視角下軀幹朝相機前傾會縮短 2D 軀幹長、
    讓比值偏大（|φ| 偏小）。此時由 B 法與信心值補位。
    """
    sh = (kp_px[J.shoulder_left] + kp_px[J.shoulder_right]) / 2.0
    hp = (kp_px[J.hip_left] + kp_px[J.hip_right]) / 2.0
    axis = sh - hp
    tl = float(np.linalg.norm(axis))
    if not np.isfinite(tl) or tl < 1e-6:
        return float("nan")
    axis = axis / tl
    perp = np.array([-axis[1], axis[0]])
    sw = abs(float(np.dot(kp_px[J.shoulder_left] - kp_px[J.shoulder_right], perp)))
    return sw / tl


@dataclass
class GravityModel:
    up: np.ndarray                    # 相機座標下的「上」單位向量（= −g 方向）
    locked: bool = True

    def update(self, *_a, **_k) -> None:
        raise RuntimeError(
            "gravity is locked after standing calibration; never update mid-exercise")

    def tilt_from_vertical_deg(self, v: np.ndarray) -> float:
        """任意向量與鉛直方向的夾角（0 = 直立）。例：torso_lean = tilt(肩中−髖中)。"""
        return angle_between(v, self.up)

    def elevation_deg(self, v: np.ndarray) -> float:
        """向量相對水平面的仰角（+ = 朝上）。例：incline_deg 用 (肩中−髖中)。"""
        return 90.0 - angle_between(v, self.up)


@dataclass
class Calibration:
    roll_deg: float
    gravity_up: list[float] | None
    shoulder_torso_ratio: float
    torso_len_px: float
    torso_len_m: float | None
    facing_deg_at_calib: float | None
    n_frames: int
    image_wh: tuple[int, int]
    skeleton: str
    warnings: list[str] = field(default_factory=list)

    @property
    def gravity(self) -> GravityModel | None:
        return None if self.gravity_up is None else GravityModel(np.asarray(self.gravity_up))

    def correct_roll(self, kp_px: np.ndarray) -> np.ndarray:
        """把 2D 像素座標轉 −roll，使站立時軀幹回到鉛直。"""
        w, h = self.image_wh
        return rotate2d(kp_px, -self.roll_deg, np.array([w / 2.0, h / 2.0]))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @staticmethod
    def load(path: Path) -> Calibration:
        d = json.loads(path.read_text(encoding="utf-8"))
        d["image_wh"] = tuple(d["image_wh"])
        return Calibration(**d)


class StandingCalibrator:
    """收集「正面站立」幾秒的影格，產生 Calibration。"""

    def __init__(self, max_torso_tilt_deg: float = 15.0, min_frames: int = 20,
                 min_vis: float = 0.6, max_facing_deg: float = 30.0):
        self.max_tilt = max_torso_tilt_deg
        self.min_frames = min_frames
        self.min_vis = min_vis
        self.max_facing = max_facing_deg
        self.frames: list[PoseFrame] = []

    def add(self, pose: PoseFrame) -> None:
        if pose.ok:
            self.frames.append(pose)

    def finish(self) -> Calibration:
        if len(self.frames) < self.min_frames:
            raise CalibrationError("too_few_frames", f"{len(self.frames)} < {self.min_frames}")
        J = joints(self.frames[0].skeleton)
        # 先檢查「是不是正面站」——側站時遠側可見度本來就低，若先檢查可見度，
        # 使用者只會看到「看不清楚」而不知道真正的原因是站錯方向。
        with3d_all = [f for f in self.frames if f.kp3d is not None]
        if with3d_all:
            facing_all = float(np.median([facing_azimuth_deg(body_frame(f.kp3d, J))
                                          for f in with3d_all]))
            if abs(facing_all) > self.max_facing:
                raise CalibrationError("not_facing_camera", f"facing {facing_all:.0f} deg")
        core = [J.shoulder_left, J.shoulder_right, J.hip_left, J.hip_right]
        good = [f for f in self.frames if float(np.min(f.vis[core])) >= self.min_vis]
        if len(good) < self.min_frames:
            raise CalibrationError("low_visibility", f"{len(good)} usable frames")

        rolls = np.array([image_roll_deg(f.kp2d_px(), J) for f in good])
        roll = float(np.median(rolls))
        warnings: list[str] = []
        if abs(roll) > self.max_tilt:
            raise CalibrationError("not_upright", f"torso tilt {roll:.1f} deg in image")
        if float(np.std(rolls)) > 3.0:
            warnings.append("unsteady_stance")

        w, h = good[0].image_wh
        center = np.array([w / 2.0, h / 2.0])
        corrected = [rotate2d(f.kp2d_px(), -roll, center) for f in good]
        ratio = float(np.median([shoulder_torso_ratio_2d(k, J) for k in corrected]))
        tl_px = float(np.median([torso_length(k, J) for k in corrected]))

        gravity_up, tl_m, facing = None, None, None
        with3d = [f for f in good if f.kp3d is not None]
        if with3d:
            ups = np.stack([unit((f.kp3d[J.shoulder_left] + f.kp3d[J.shoulder_right]) / 2
                                 - (f.kp3d[J.hip_left] + f.kp3d[J.hip_right]) / 2)
                            for f in with3d])
            g = unit(np.median(ups, axis=0))
            gravity_up = [float(x) for x in g]
            tl_m = float(np.median([torso_length(f.kp3d, J) for f in with3d]))
            # 參考肩寬比必須在「正面」取得；側站校準會讓之後所有方位角偏小（已在上方擋下）
            facing = float(np.median([facing_azimuth_deg(body_frame(f.kp3d, J))
                                      for f in with3d]))

        return Calibration(roll_deg=roll, gravity_up=gravity_up, shoulder_torso_ratio=ratio,
                           torso_len_px=tl_px, torso_len_m=tl_m, facing_deg_at_calib=facing,
                           n_frames=len(good), image_wh=(w, h), skeleton=good[0].skeleton,
                           warnings=warnings)
