"""相機視角（方位角）估計（04 §4.2、計畫 T1.6）。

方位角 φ 的約定（全專案一致）：
    0°   = 受試者正對相機
    +90° = 受試者「身體前方」朝向畫面右側（相機看到他的左側身）
    −90° = 身體前方朝向畫面左側（相機看到他的右側身）
    ±180°= 背對相機

三個方法：
  A  2D 肩寬投影比 → |φ|（穩健，需校準的參考比值）
  B  3D 面向向量（world landmarks）→ 帶正負號且分得出前後，但 z 噪聲大
  C  鼻尖相對肩中點的水平偏移 → 正負號

融合：|φ| 主要取 A；符號取 B（B 不可用時取 C）；前/後由 B 決定。
A 與 B 的分歧（折疊到 0–90° 後比較）超過 disagree_deg 時降低信心。

A 的前提是「軀幹在影像中大致直立」。深蹲時軀幹前傾，正面附近的 2D 軀幹長被透視縮短，
A 會把 |φ| 估小（合成測試台：前傾 42° 時最多差 17°）。因此有重力方向時，
依軀幹前傾角把權重從 A 移到 B：前傾 ≤15° 全信 A，≥35° 全信 B。

★ 使用建議（給 W2 的 FSM）：視角應在 READY/站立相位估計並「凍結」到該組結束，
  不要在每一下深蹲的底部重新判斷視角合約——那正是兩個方法都最不可靠的時刻。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from coach.geometry.calibration import DEFAULT_SHOULDER_TORSO_RATIO, shoulder_torso_ratio_2d
from coach.geometry.frames import body_frame, facing_azimuth_deg
from coach.perception.skeletons import Joints


@dataclass(frozen=True)
class ViewEstimate:
    phi: float            # 融合結果（度）
    phi_a: float          # A 法 |φ|（0–90）
    phi_b: float          # B 法（−180–180），無 3D 時為 NaN
    sign_c: float         # C 法符號（−1/0/+1）
    conf: float           # 0–1
    calibrated: bool

    @property
    def abs_phi(self) -> float:
        return abs(self.phi)


def fold_to_90(phi: float) -> float:
    """把 −180..180 折疊到 0..90（前/後、左/右不分）以便與 A 比較。"""
    a = abs(phi)
    return 180.0 - a if a > 90 else a


def azimuth_a(kp_px_roll_corrected: np.ndarray, J: Joints, ref_ratio: float) -> float:
    r = shoulder_torso_ratio_2d(kp_px_roll_corrected, J)
    if not np.isfinite(r) or ref_ratio <= 0:
        return float("nan")
    return float(np.degrees(np.arccos(np.clip(r / ref_ratio, 0.0, 1.0))))


def sign_c(kp_px_roll_corrected: np.ndarray, J: Joints, deadband_px: float = 2.0) -> float:
    kp = kp_px_roll_corrected
    nose_x = kp[J.nose][0]
    mid_x = (kp[J.shoulder_left][0] + kp[J.shoulder_right][0]) / 2
    d = nose_x - mid_x
    return 0.0 if abs(d) < deadband_px else float(np.sign(d))


def estimate_view(kp_px_roll_corrected: np.ndarray, kp3d: np.ndarray | None, J: Joints,
                  ref_ratio: float | None, disagree_deg: float = 20.0,
                  kp_conf: float = 1.0, gravity_up: np.ndarray | None = None,
                  torso_lean_deg: float | None = None) -> ViewEstimate:
    calibrated = ref_ratio is not None
    ref = ref_ratio if ref_ratio is not None else DEFAULT_SHOULDER_TORSO_RATIO
    a = azimuth_a(kp_px_roll_corrected, J, ref)
    c = sign_c(kp_px_roll_corrected, J)
    b = float("nan")
    if kp3d is not None:
        bf = body_frame(kp3d, J)
        b = facing_azimuth_deg(bf, gravity_up)

    if np.isfinite(b):
        sign = np.sign(b) if b != 0 else (c or 1.0)
        trust_a = 1.0
        if np.isfinite(a):
            lean = torso_lean_deg if torso_lean_deg is not None else 0.0
            trust_a = float(np.clip((35.0 - lean) / 20.0, 0.0, 1.0))
            mag = trust_a * a + (1.0 - trust_a) * fold_to_90(b)
        else:
            mag = fold_to_90(b)
        phi = float(sign * (180.0 - mag if abs(b) > 90 else mag))
        diff = abs(fold_to_90(b) - a) if np.isfinite(a) else disagree_deg
        agree = float(np.clip(1.0 - max(diff - 0.5 * disagree_deg, 0.0) / disagree_deg, 0.3, 1.0))
        if np.isfinite(a) and trust_a < 0.05:
            agree = 0.8                   # 躺著／深度前傾：A 法前提不成立，不拿它來扣 B 的信心
    elif np.isfinite(a):
        phi = float((c or 1.0) * a)
        agree = 0.6                       # 只有單一方法，信心打折
    else:
        return ViewEstimate(float("nan"), a, b, c, 0.0, calibrated)

    conf = agree * (1.0 if calibrated else 0.6) * float(np.clip(kp_conf, 0.0, 1.0))
    return ViewEstimate(phi=phi, phi_a=a, phi_b=b, sign_c=c, conf=conf, calibrated=calibrated)
