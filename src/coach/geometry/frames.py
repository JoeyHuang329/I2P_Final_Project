"""人體中心座標系（04 §3.4、計畫 T1.4）。

★ 軸向採 ISB 建議（Wu et al., 2002, J Biomech 35:543）的骨盆/軀幹慣例：
      X = 前（anterior）   Y = 上（superior，髖→肩）   Z = 右（受試者右側）
  三軸成右手系，R 的列依序為 [X, Y, Z]，det(R) = +1。

為什麼不照計畫書的「x: 左→右, y: 髖→頭, z = x × y」？
  因為 cross(右, 上) 指向「後方」，不是計畫書註解寫的「背→前」。
  若照抄，面向方向會整整差 180°，而 W1 的轉圈驗證剛好看不出來（曲線一樣平滑）。
  改成 ISB 慣例後，「前」是用 cross(上, 右) 算出來的，右手系與語意同時成立，
  也與生物力學文獻的座標用語一致，報告裡可以直接引用。

另一個刻意的選擇：側向軸用「髖」而不是「肩」——肩胛前引/後收會讓肩軸亂動，髖穩定得多。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from coach.geometry.angles import unit
from coach.perception.skeletons import Joints


@dataclass(frozen=True)
class BodyFrame:
    R: np.ndarray          # (3,3)，列 = [forward, up, right]，以「輸入座標系」表示
    origin: np.ndarray     # 髖中點
    valid: bool

    @property
    def forward(self) -> np.ndarray:
        return self.R[0]

    @property
    def up(self) -> np.ndarray:
        return self.R[1]

    @property
    def right(self) -> np.ndarray:
        return self.R[2]

    def to_body(self, pts: np.ndarray) -> np.ndarray:
        """把 (K,3) 點轉到人體座標（欄位順序：前、上、右）。"""
        return (pts - self.origin) @ self.R.T


def body_frame(kp3d: np.ndarray, J: Joints) -> BodyFrame:
    hip_l, hip_r = kp3d[J.hip_left], kp3d[J.hip_right]
    hip_c = (hip_l + hip_r) / 2.0
    sh_c = (kp3d[J.shoulder_left] + kp3d[J.shoulder_right]) / 2.0

    up = unit(sh_c - hip_c)
    right = hip_r - hip_l
    right = unit(right - np.dot(right, up) * up)     # Gram-Schmidt：去掉與 up 平行的分量
    forward = np.cross(up, right)                    # ISB：X = Y × Z
    R = np.stack([forward, up, right])
    valid = bool(np.all(np.isfinite(R)))
    return BodyFrame(R=R, origin=hip_c, valid=valid)


def facing_azimuth_deg(bf: BodyFrame, gravity_up: np.ndarray | None = None) -> float:
    """以相機座標（OpenCV/MediaPipe world：x 右、y 下、z 遠離相機）表示的面向方位角。

    0° = 正對相機；+90° = 身體前方朝向畫面右側；±180° = 背對相機。

    有 gravity_up（站立校準後）時，先把「身體前方」與「指向相機的方向」都投影到水平面再量角度。
    否則軀幹前傾（深蹲）與相機翻滾會耦合：前方向量往下傾的分量被翻滾轉成橫向分量，
    合成測試台上 7° roll + 深蹲會造成約 3° 的假方位角。
    """
    if not bf.valid:
        return float("nan")
    f = bf.forward
    if gravity_up is None:
        return float(np.degrees(np.arctan2(f[0], -f[2])))
    up = unit(np.asarray(gravity_up, dtype=np.float64))
    to_cam = np.array([0.0, 0.0, -1.0])
    ch = unit(to_cam - np.dot(to_cam, up) * up)       # 水平面上「指向相機」
    xh = np.cross(up, ch)                              # 水平面上「畫面右側」
    h = f - np.dot(f, up) * up
    return float(np.degrees(np.arctan2(np.dot(h, xh), np.dot(h, ch))))
