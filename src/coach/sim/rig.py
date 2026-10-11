"""合成骨架測試台（新增任務 T1.8）：已知真值的 MediaPipe-33 骨架 + 針孔相機投影。

為什麼需要它：
* W1 的幾何（人體座標系、翻滾角校正、方位角）只能靠「站在鏡頭前目測」驗收，
  無法進 CI，也無法量化誤差。這個測試台給定 (yaw, roll, 深蹲深度, 距離)，
  產生「如果 MediaPipe 完美的話會輸出什麼」，於是每個幾何函式都能寫成有真值的單元測試。
* 沒有 webcam、沒有模型檔的機器（CI、Colab、工作站）也能跑整條管線。

座標約定：
* 骨架模板以 ISB 人體座標定義：X 前、Y 上、Z 右（公尺，髖中點為原點）。
* 相機座標 = OpenCV / MediaPipe world：x 右、y 下、z 遠離相機。
* 方位角 φ 依 geometry/view.py 的約定（+90° = 身體前方朝畫面右）。
* 相機翻滾 roll：影像在畫面上順時針旋轉 roll 度（等效於相機逆時針傾斜）。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.perception.types import PoseFrame

# ── 站姿模板（ISB：前, 上, 右），粗略的成人比例 ──
SHANK, THIGH, TORSO = 0.43, 0.45, 0.52
HIP_HALF, SHOULDER_HALF = 0.10, 0.19


@dataclass(frozen=True)
class RigParams:
    yaw_deg: float = 0.0          # 方位角 φ
    roll_deg: float = 0.0         # 相機翻滾
    squat: float = 0.0            # 0 = 站直，1 = 深蹲到底（膝內角約 75°）
    distance_m: float = 3.0       # 相機到髖中點距離
    cam_height_m: float = 0.0     # 相機相對髖的高度（+ = 高於髖）
    image_wh: tuple[int, int] = (1280, 720)
    hfov_deg: float = 65.0


def _template(squat: float) -> np.ndarray:
    """回傳 (33,3) ISB 座標的關節位置（髖中點為原點）。"""
    P = np.zeros((33, 3))
    flex = 105.0 * float(np.clip(squat, 0, 1))      # 膝屈曲角（內角 = 180 − flex）
    a = np.radians(0.40 * flex)                       # 脛骨前傾
    b = np.radians(0.60 * flex)                       # 股骨相對鉛直後傾
    g = np.radians(0.40 * flex)                       # 軀幹前傾

    for side, z in (("left", -1.0), ("right", +1.0)):
        ankle = np.array([0.0, 0.0, z * HIP_HALF])
        knee = ankle + SHANK * np.array([np.sin(a), np.cos(a), 0.0])
        hip = knee + THIGH * np.array([-np.sin(b), np.cos(b), 0.0])
        P[getattr(J, f"ankle_{side}")] = ankle
        P[getattr(J, f"knee_{side}")] = knee
        P[getattr(J, f"hip_{side}")] = hip
        P[getattr(J, f"heel_{side}")] = ankle + np.array([-0.06, -0.05, 0.0])
        P[getattr(J, f"foot_index_{side}")] = ankle + np.array([0.16, -0.06, z * 0.01])

    hip_c = (P[J.hip_left] + P[J.hip_right]) / 2
    trunk = np.array([np.sin(g), np.cos(g), 0.0])
    sh_c = hip_c + TORSO * trunk
    for side, z in (("left", -1.0), ("right", +1.0)):
        sh = sh_c + np.array([0, 0, z * SHOULDER_HALF])
        P[getattr(J, f"shoulder_{side}")] = sh
        # 深蹲時手臂前平舉以保持平衡；站立時自然下垂
        arm = np.array([np.sin(np.radians(80 * squat)), -np.cos(np.radians(80 * squat)), 0.0])
        P[getattr(J, f"elbow_{side}")] = sh + 0.29 * arm + np.array([0, 0, z * 0.02])
        P[getattr(J, f"wrist_{side}")] = sh + 0.55 * arm + np.array([0, 0, z * 0.03])
    head = sh_c + 0.20 * trunk
    fwd = np.array([np.cos(g), -np.sin(g), 0.0])     # 頭部前方（垂直於軀幹）
    P[J.nose] = head + 0.10 * fwd
    for i, z in ((1, -.02), (2, -.035), (3, -.05), (4, .02), (5, .035), (6, .05)):
        P[i] = head + 0.08 * fwd + np.array([0, 0.035, z])       # 眼睛周圍
    P[J.ear_left] = head + np.array([0, 0.02, -0.08])
    P[J.ear_right] = head + np.array([0, 0.02, 0.08])
    P[9] = head + 0.09 * fwd + np.array([0, -0.03, -0.025])      # mouth
    P[10] = head + 0.09 * fwd + np.array([0, -0.03, 0.025])
    for side, base in (("left", 17), ("right", 18)):           # pinky/index/thumb
        w = P[getattr(J, f"wrist_{side}")]
        P[base] = P[base + 2] = P[base + 4] = w + np.array([0.03, -0.05, 0])
    return P - hip_c                                           # 髖中點為原點


def isb_to_camera(yaw_deg: float) -> np.ndarray:
    """回傳 3x3 矩陣 M，使 p_cam = M @ p_isb（只含方位角，不含 roll）。"""
    t = np.radians(yaw_deg)
    forward = np.array([np.sin(t), 0.0, -np.cos(t)])
    up = np.array([0.0, -1.0, 0.0])
    right = np.cross(forward, up)                    # ISB: Z = X × Y
    return np.stack([forward, up, right], axis=1)    # 欄 = ISB 軸在相機座標中的方向


def roll_matrix(roll_deg: float) -> np.ndarray:
    """繞相機光軸旋轉，讓影像在畫面上順時針轉 roll 度。"""
    t = np.radians(roll_deg)
    c, s = np.cos(t), np.sin(t)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def render(params: RigParams, t: float = 0.0, frame_idx: int = 0,
           rng: np.random.Generator | None = None, noise_px: float = 0.0,
           noise_z_m: float = 0.0) -> PoseFrame:
    """產生一幀「完美 MediaPipe」輸出（可加雜訊）。"""
    W, H = params.image_wh
    P = _template(params.squat)
    M = roll_matrix(params.roll_deg) @ isb_to_camera(params.yaw_deg)
    world = P @ M.T                                   # MediaPipe world：髖中心原點、相機對齊

    cam = world + np.array([0.0, params.cam_height_m, params.distance_m])
    f = (W / 2) / np.tan(np.radians(params.hfov_deg / 2))
    u = f * cam[:, 0] / cam[:, 2] + W / 2
    v = f * cam[:, 1] / cam[:, 2] + H / 2
    px = np.stack([u, v], axis=1)

    # 可見度：遠側身體（側向朝外）較低，模擬 MediaPipe 在側面視角的行為
    right_cam = M[:, 2]
    vis = np.full(33, 0.98)
    far_right = right_cam[2] > 0.3                    # 右側朝遠離相機
    far_left = right_cam[2] < -0.3
    for name in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle", "heel", "foot_index", "ear"):
        if far_right:
            vis[getattr(J, f"{name}_right")] = 0.55
        if far_left:
            vis[getattr(J, f"{name}_left")] = 0.55

    if rng is not None and noise_px > 0:
        px = px + rng.normal(0, noise_px, px.shape)
    if rng is not None and noise_z_m > 0:
        world = world + rng.normal(0, 1, world.shape) * np.array([0.3, 0.3, 1.0]) * noise_z_m

    kp2d = px / np.array([W, H])
    return PoseFrame(ts=t, kp2d=kp2d, vis=vis, skeleton="mediapipe33", ok=True,
                     image_wh=(W, H), kp3d=world, frame_idx=frame_idx, backend="synthetic")


def motion_params(motion: str, base: RigParams, t: float, period_s: float = 2.5,
                  depths: tuple[float, ...] | list[float] = (1.0,), stand_s: float = 0.0
                  ) -> RigParams:
    """依時間產生動作參數。

    squat：先站 stand_s 秒，之後每 period_s 一下；第 k 下的深度 = depths[k % len(depths)]
           （1.0 ≈ 膝角 75°，0.45 ≈ 膝角 133° 的半程）。
    turn ：原地轉一圈（12 秒），W1 驗收用。
    idle ：不動。
    """
    from dataclasses import replace

    if motion == "squat":
        if t < stand_s:
            return replace(base, squat=0.0)
        k = int((t - stand_s) // period_s)
        phase = ((t - stand_s) % period_s) / period_s
        d = float(depths[k % len(depths)])
        return replace(base, squat=d * (0.5 - 0.5 * np.cos(2 * np.pi * phase)))
    if motion == "turn":
        return replace(base, yaw_deg=(base.yaw_deg + 360.0 * t / 12.0 + 180) % 360 - 180)
    return base


def true_rep_count(seconds: float, period_s: float, stand_s: float,
                   depths: tuple[float, ...] | list[float], full_threshold: float = 0.8
                   ) -> tuple[int, int]:
    """合成序列的真值：(完整的下數, 全部下數)。只算在 seconds 內「完整做完」的下。"""
    n = max(int((seconds - stand_s) // period_s), 0)
    full = sum(1 for k in range(n) if depths[k % len(depths)] >= full_threshold)
    return full, n


def blank_frame(image_wh: tuple[int, int]) -> np.ndarray:
    """合成來源的背景影像（中灰牆 + 較亮地板，亮度足以通過架機檢核的光線檢查）。"""
    W, H = image_wh
    img = np.full((H, W, 3), 105, dtype=np.uint8)
    img[int(H * 0.82):, :] = 130
    return img
