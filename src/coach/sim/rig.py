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
REF_HEIGHT_M = 1.73     # 模板的等效身高（踝高 0.08 + 踝→肩 1.40 + 肩→頭頂 0.25）；height_m 依此縮放


@dataclass(frozen=True)
class RigParams:
    yaw_deg: float = 0.0          # 方位角 φ（俯臥姿勢時：+90° = 頭朝畫面右）
    roll_deg: float = 0.0         # 相機翻滾
    squat: float = 0.0            # 0 = 站直，1 = 深蹲到底（膝內角約 75°）
    pose: str = "stand"           # stand | pushup | plank（W3）
    depth: float = 0.0            # 伏地挺身：0 = 手臂打直，1 = 最低（肘內角約 60°）
    sag_deg: float = 0.0          # 俯臥姿勢的身體線偏折：+ = 塌腰、− = 翹臀（= body_line_deg 真值）
    distance_m: float = 3.0       # 相機到髖中點距離
    cam_height_m: float = 0.0     # 相機相對髖的高度（+ = 高於髖）
    image_wh: tuple[int, int] = (1280, 720)
    hfov_deg: float = 65.0
    # ── v1（程式碼包 A）：變化參數。預設值 = W3 的行為，舊測試與黃金錄檔不受影響 ──
    height_m: float | None = None       # 身高；None = 模板原尺寸（約 REF_HEIGHT_M）
    support: str = "floor"              # 伏地挺身支點：floor | chair | box（腳墊高）| knees | wall
    support_height_m: float = 0.45      # chair：手撐的高度；box：腳墊的高度（不隨身高縮放）
    feet_to_wall_m: float = 0.8         # wall：腳尖到牆的水平距離
    hand_width_ratio: float | None = None    # 兩腕距 ÷ 兩肩距（None = W3 的 1.1）
    stance_width_ratio: float | None = None  # 兩踝距 ÷ 兩肩距（None = W3 的與髖同寬）
    valgus: float = 0.0                 # 膝內夾：膝距相對同一站距中立位置的下降比例（0.35 = 下降 35%）
    split_ratio: float | None = None    # 分腿蹲：前後踝距 ÷ 腿長；None = 雙腳平行站
    leg_mode: str = "double"
    jack_mode: str = "standard"
    burpee_mode: str = "standard"
    cycle: float = 0.0
    cycle_side: str = "left"
    front_leg: str = "left"             # 分腿蹲哪一腳在前


def _template(squat: float, stance_width_ratio: float | None = None,
              valgus: float = 0.0) -> np.ndarray:
    """回傳 (33,3) ISB 座標的關節位置（髖中點為原點）。

    stance_width_ratio：兩踝距 ÷ 兩肩距（None = W3：踝與髖同寬）；膝的橫向位置在髖與踝之間線性內插。
    valgus：膝距相對中立位置下降的比例（SQ_VALGUS 的注入，真值 = kasr 的下降比例）。
    """
    P = np.zeros((33, 3))
    ankle_half = HIP_HALF if stance_width_ratio is None else stance_width_ratio * SHOULDER_HALF
    knee_half = HIP_HALF + (ankle_half - HIP_HALF) * THIGH / (THIGH + SHANK)
    knee_half *= 1.0 - float(np.clip(valgus, 0.0, 0.9))
    flex = 105.0 * float(np.clip(squat, 0, 1))      # 膝屈曲角（內角 = 180 − flex）
    a = np.radians(0.40 * flex)                       # 脛骨前傾
    b = np.radians(0.60 * flex)                       # 股骨相對鉛直後傾
    g = np.radians(0.40 * flex)                       # 軀幹前傾

    for side, z in (("left", -1.0), ("right", +1.0)):
        ankle = np.array([0.0, 0.0, z * ankle_half])
        knee = ankle + SHANK * np.array([np.sin(a), np.cos(a), 0.0])
        knee[2] = z * knee_half
        hip = knee + THIGH * np.array([-np.sin(b), np.cos(b), 0.0])
        hip[2] = z * HIP_HALF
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


# ── 俯臥模板（W3：伏地挺身、前臂棒式）──
# 座標：X = 頭的方向（水平）、Y = 上、Z = 受試者右側；地面 y = 0；最後平移成髖中點為原點。
# render() 以同一個 isb_to_camera() 投影，所以 yaw = 90 就是標準的側面視角（頭朝畫面右）。
UPPER_ARM, FOREARM = 0.30, 0.27
BODY_LEN = SHANK + THIGH + TORSO                 # 踝 → 肩，直線時 1.40 m
ANKLE_H, WRIST_H = 0.10, 0.02                    # 腳尖踩地時踝高、手腕高
PUSHUP_SH_TOP, PUSHUP_SH_BOTTOM = WRIST_H + UPPER_ARM + FOREARM, 0.30
PLANK_ELBOW_H = 0.05


def _angle(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    u, v = a - b, c - b
    return float(np.degrees(np.arccos(np.clip(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v)),
                                              -1, 1))))


def _sag_offset(sh: np.ndarray, ankle: np.ndarray, hip_on_line: np.ndarray, sag_deg: float) -> float:
    """找出髖往下的垂直偏移 d，使 180 − ∠(肩, 髖, 踝) = |sag_deg|（二分法；d 的符號跟 sag）。"""
    if abs(sag_deg) < 1e-6:
        return 0.0
    e = (sh - ankle) / np.linalg.norm(sh - ankle)
    n_up = np.array([-e[1], e[0]])
    lo, hi = 0.0, 0.5
    for _ in range(40):
        d = (lo + hi) / 2
        hip = hip_on_line - np.sign(sag_deg) * d * n_up
        if 180.0 - _angle(sh, hip, ankle) < abs(sag_deg):
            lo = d
        else:
            hi = d
    return float(np.sign(sag_deg) * (lo + hi) / 2)


def _template_prone(kind: str, depth: float, sag_deg: float) -> np.ndarray:
    """伏地挺身（kind="pushup"，depth 0–1）或前臂棒式（kind="plank"）。回傳 (33,3)，髖中點為原點。

    身體以腳尖為支點轉動：肩的高度由 depth 決定、肩永遠在離踝 BODY_LEN 的圓上；
    手腕固定在地上，手肘由兩節手臂的逆運動學求出（手肘朝後上方，與真人一致）。
    """
    P = np.zeros((33, 3))
    if kind == "pushup":
        h = PUSHUP_SH_TOP - float(np.clip(depth, 0, 1)) * (PUSHUP_SH_TOP - PUSHUP_SH_BOTTOM)
        ankle_x = -np.sqrt(BODY_LEN ** 2 - (PUSHUP_SH_TOP - ANKLE_H) ** 2)   # 頂端時肩在手腕正上方
    elif kind == "plank":
        h = PLANK_ELBOW_H + UPPER_ARM
        ankle_x = -np.sqrt(BODY_LEN ** 2 - (h - ANKLE_H) ** 2)
    else:
        raise ValueError(f"unknown prone pose '{kind}'")
    ankle = np.array([ankle_x, ANKLE_H])
    beta = np.arcsin((h - ANKLE_H) / BODY_LEN)
    e = np.array([np.cos(beta), np.sin(beta)])
    sh = ankle + BODY_LEN * e
    hip_line = ankle + (SHANK + THIGH) * e
    d = _sag_offset(sh, ankle, hip_line, sag_deg)
    hip = hip_line - d * np.array([-e[1], e[0]])
    knee = ankle + SHANK * (hip - ankle) / np.linalg.norm(hip - ankle)

    if kind == "pushup":
        wrist = np.array([0.0, WRIST_H])
        D = float(np.clip(np.linalg.norm(sh - wrist), 1e-6, UPPER_ARM + FOREARM - 1e-9))
        u = (sh - wrist) / D
        along = (FOREARM ** 2 - UPPER_ARM ** 2 + D ** 2) / (2 * D)
        hh = np.sqrt(max(FOREARM ** 2 - along ** 2, 0.0))
        n = np.array([-u[1], u[0]])
        if n[0] > 0:                                   # 手肘朝腳的方向（後上方）
            n = -n
        elbow = wrist + along * u + hh * n
        fingers = wrist + np.array([0.08, -0.01])
    else:
        elbow = np.array([0.0, PLANK_ELBOW_H])
        wrist = np.array([0.25, 0.04])
        fingers = wrist + np.array([0.08, -0.01])

    head = sh + 0.22 * e
    up = np.array([-e[1], e[0]])
    nose = head + 0.06 * e - 0.08 * up
    heel = ankle + np.array([-0.05, 0.04])
    toe = ankle + np.array([0.05, -0.08])

    def put(name: str, xy: np.ndarray, z: float) -> None:
        P[getattr(J, name)] = np.array([xy[0], xy[1], z])

    for side, s in (("left", -1.0), ("right", 1.0)):
        put(f"shoulder_{side}", sh, s * SHOULDER_HALF)
        put(f"elbow_{side}", elbow, s * 0.24)
        put(f"wrist_{side}", wrist, s * 0.21)
        put(f"hip_{side}", hip, s * HIP_HALF)
        put(f"knee_{side}", knee, s * HIP_HALF)
        put(f"ankle_{side}", ankle, s * 0.12)
        put(f"heel_{side}", heel, s * 0.12)
        put(f"foot_index_{side}", toe, s * 0.13)
        put(f"ear_{side}", head + 0.02 * up, s * 0.08)
    P[J.nose] = np.array([nose[0], nose[1], 0.0])
    for i, z in ((1, -.02), (2, -.035), (3, -.05), (4, .02), (5, .035), (6, .05)):
        P[i] = np.array([*(head + 0.07 * e - 0.05 * up), z])
    P[9] = np.array([*(nose - 0.02 * e), -0.025])
    P[10] = np.array([*(nose - 0.02 * e), 0.025])
    for base, s in ((17, -1.0), (18, 1.0)):
        P[base] = P[base + 2] = P[base + 4] = np.array([*fingers, s * 0.21])
    hip_c = (P[J.hip_left] + P[J.hip_right]) / 2
    return P - hip_c


# ── v1（程式碼包 A）：分腿蹲與「有支撐物」的伏地挺身 ──
ANKLE_STAND_H = 0.08          # 站姿時踝離地高度（模板的踝在 y = 0，地面在 y = −0.08）
KNEE_FLOOR_H = 0.06           # 跪姿：膝著地時的關節中心高度
PUSHUP_BOTTOM_REACH = 0.28    # 最低點時肩到腕的距離（m，REF 身高）：肘內角約 60°，與 W3 一致


def _ik_knee(hip: np.ndarray, ankle: np.ndarray, thigh: float, shank: float) -> np.ndarray:
    """矢狀面兩節逆運動學（X 前、Y 上）：膝蓋朝前。"""
    d = ankle - hip
    D = float(np.clip(np.linalg.norm(d), 1e-6, thigh + shank - 1e-9))
    u = d / D
    along = (thigh ** 2 - shank ** 2 + D ** 2) / (2 * D)
    hh = np.sqrt(max(thigh ** 2 - along ** 2, 0.0))
    n = np.array([-u[1], u[0]])
    if n[0] < 0:
        n = -n
    return hip + along * u + hh * n


def _template_split(depth: float, split_ratio: float, front_leg: str) -> np.ndarray:
    """分腿蹲（ISB，髖中點為原點）。depth 0 = 頂端、1 = 前腳膝內角約 90°。後腳踮腳尖。"""
    P = _template(0.0)                                # 上半身沿用站姿模板（軀幹直立）
    leg = SHANK + THIGH
    step = split_ratio * leg
    xf, xb = 0.55 * step, -0.45 * step                # 髖略偏前腳
    back_lift = 0.08                                   # 後腳跟抬起 → 踝高 0.08
    reach = 0.985 * leg
    h_top = min(np.sqrt(max(reach ** 2 - xf ** 2, 0.01)),
                np.sqrt(max(reach ** 2 - xb ** 2, 0.01)) + back_lift)
    d90 = np.sqrt(THIGH ** 2 + SHANK ** 2)             # 前腳膝 90° 時髖到踝的距離
    h_bot = np.sqrt(max(d90 ** 2 - xf ** 2, 0.01))
    h = h_top - float(np.clip(depth, 0, 1.2)) * (h_top - h_bot)
    back = "right" if front_leg == "left" else "left"
    for side, z in (("left", -1.0), ("right", +1.0)):
        front = side != back
        hip2 = np.array([0.0, 0.0])
        ankle2 = np.array([xf, -h]) if front else np.array([xb, -h + back_lift])
        knee2 = _ik_knee(hip2, ankle2, THIGH, SHANK)
        P[getattr(J, f"hip_{side}")] = np.array([0.0, 0.0, z * HIP_HALF])
        P[getattr(J, f"knee_{side}")] = np.array([*knee2, z * HIP_HALF])
        P[getattr(J, f"ankle_{side}")] = np.array([*ankle2, z * HIP_HALF])
        if front:
            heel, toe = ankle2 + np.array([-0.06, -0.05]), ankle2 + np.array([0.16, -0.06])
        else:
            heel, toe = ankle2 + np.array([-0.06, 0.02]), ankle2 + np.array([0.12, -0.13])
        P[getattr(J, f"heel_{side}")] = np.array([*heel, z * HIP_HALF])
        P[getattr(J, f"foot_index_{side}")] = np.array([*toe, z * HIP_HALF])
    hip_c = (P[J.hip_left] + P[J.hip_right]) / 2
    return P - hip_c


def _circle_intersect(c0: np.ndarray, r0: float, c1: np.ndarray, r1: float) -> np.ndarray:
    """兩圓交點中 y 較大者；不相交時退回 c0 圓上最接近 c1 的點。"""
    d = c1 - c0
    D = float(np.linalg.norm(d))
    if D < 1e-9 or D > r0 + r1 or D < abs(r0 - r1):
        return c0 + r0 * d / max(D, 1e-9)
    a = (r0 ** 2 - r1 ** 2 + D ** 2) / (2 * D)
    h = np.sqrt(max(r0 ** 2 - a ** 2, 0.0))
    m = c0 + a * d / D
    n = np.array([-d[1], d[0]]) / D
    p1, p2 = m + h * n, m - h * n
    return p1 if p1[1] >= p2[1] else p2


def _template_pushup_support(depth: float, sag_deg: float, support: str, support_h: float,
                             feet_to_wall: float, hand_width_ratio: float | None,
                             scale: float) -> np.ndarray:
    """有支撐物的伏地挺身（座標同 _template_prone：X = 頭的方向、Y = 上、地面 y = 0）。

    floor / chair / box / knees：頂端時手臂鉛直（手腕在肩正下方），支點（腳尖或膝）在地面或墊高物上；
    wall：手撐牆（高度 ≈ 站姿肩高），腳尖離牆 feet_to_wall。
    肩的位置 = 「以支點為圓心、半徑 = 支點→肩」與「以手腕為圓心、半徑 = 手臂伸展長」兩圓的交點。
    除了 support_h 與 feet_to_wall 之外，所有長度都乘上 scale（身高 / REF_HEIGHT_M）。
    """
    sh_, th_, to_ = SHANK * scale, THIGH * scale, TORSO * scale
    ua, fa = UPPER_ARM * scale, FOREARM * scale
    d_top, d_bot = 0.995 * (ua + fa), PUSHUP_BOTTOM_REACH * scale
    reach = d_top - float(np.clip(depth, 0, 1)) * (d_top - d_bot)
    knees = support == "knees"
    lb = th_ + to_ if knees else sh_ + th_ + to_       # 支點 → 肩
    if support == "wall":
        wrist = np.array([0.0, ANKLE_STAND_H + 0.95 * (sh_ + th_ + to_)])
        pivot = np.array([-feet_to_wall, ANKLE_STAND_H])
    else:
        wrist = np.array([0.0, WRIST_H + (support_h if support == "chair" else 0.0)])
        piv_y = KNEE_FLOOR_H if knees else ANKLE_H + (support_h if support == "box" else 0.0)
        sh_top = wrist + np.array([0.0, d_top])
        dy = sh_top[1] - piv_y
        pivot = np.array([sh_top[0] - np.sqrt(max(lb ** 2 - dy ** 2, 1e-6)), piv_y])
    sh = _circle_intersect(pivot, lb, wrist, reach)
    e = (sh - pivot) / np.linalg.norm(sh - pivot)
    up = np.array([-e[1], e[0]])
    if knees:
        knee = pivot
        hip_line = knee + th_ * e
        d = _sag_offset(sh, knee, hip_line, sag_deg)
        hip = hip_line - d * up
        ankle = np.array([knee[0] - sh_, KNEE_FLOOR_H + 0.02])
        toe = ankle + np.array([-0.10, -0.06])
        heel = ankle + np.array([0.02, 0.07])
    else:
        ankle = pivot
        hip_line = ankle + (sh_ + th_) * e
        d = _sag_offset(sh, ankle, hip_line, sag_deg)
        hip = hip_line - d * up
        knee = ankle + sh_ * (hip - ankle) / np.linalg.norm(hip - ankle)
        heel = ankle + np.array([-0.05, 0.04])
        toe = ankle + np.array([0.05, -0.08])

    D = float(np.clip(np.linalg.norm(sh - wrist), 1e-6, ua + fa - 1e-9))
    u = (sh - wrist) / D
    along = (fa ** 2 - ua ** 2 + D ** 2) / (2 * D)
    hh = np.sqrt(max(fa ** 2 - along ** 2, 0.0))
    n = np.array([-u[1], u[0]])
    if (support == "wall" and n[1] > 0) or (support != "wall" and n[0] > 0):
        n = -n                                         # 手肘朝下（牆）／朝腳的方向（地面）
    elbow = wrist + along * u + hh * n
    fingers = wrist + (np.array([0.0, 0.08]) if support == "wall" else np.array([0.08, -0.01]))

    head = sh + 0.22 * scale * e
    nose = head + 0.06 * scale * e - 0.08 * scale * up
    sh_half = SHOULDER_HALF * scale
    w_half = (1.105 if hand_width_ratio is None else hand_width_ratio) * sh_half
    e_half = max(w_half, sh_half) + 0.03 * scale
    P = np.zeros((33, 3))

    def put(name: str, xy: np.ndarray, z: float) -> None:
        P[getattr(J, name)] = np.array([xy[0], xy[1], z])

    for side, s_ in (("left", -1.0), ("right", 1.0)):
        put(f"shoulder_{side}", sh, s_ * sh_half)
        put(f"elbow_{side}", elbow, s_ * e_half)
        put(f"wrist_{side}", wrist, s_ * w_half)
        put(f"hip_{side}", hip, s_ * HIP_HALF * scale)
        put(f"knee_{side}", knee, s_ * HIP_HALF * scale)
        put(f"ankle_{side}", ankle, s_ * 0.12 * scale)
        put(f"heel_{side}", heel, s_ * 0.12 * scale)
        put(f"foot_index_{side}", toe, s_ * 0.13 * scale)
        put(f"ear_{side}", head + 0.02 * up, s_ * 0.08 * scale)
    P[J.nose] = np.array([nose[0], nose[1], 0.0])
    for i, z in ((1, -.02), (2, -.035), (3, -.05), (4, .02), (5, .035), (6, .05)):
        P[i] = np.array([*(head + 0.07 * scale * e - 0.05 * scale * up), z])
    P[9] = np.array([*(nose - 0.02 * e), -0.025])
    P[10] = np.array([*(nose - 0.02 * e), 0.025])
    for base, s_ in ((17, -1.0), (18, 1.0)):
        P[base] = P[base + 2] = P[base + 4] = np.array([*fingers, s_ * w_half])
    hip_c = (P[J.hip_left] + P[J.hip_right]) / 2
    return P - hip_c


def _pose_points(params: RigParams) -> np.ndarray:
    """依 RigParams 選模板。W3 的參數組合走原本的程式路徑（黃金錄檔與舊測試的數字不變）。"""
    scale = 1.0 if params.height_m is None else params.height_m / REF_HEIGHT_M
    if params.pose == "leg_raise":
        return _template_leg_raise(params) * scale
    if params.pose == "jack":
        return _template_jack(params) * scale
    if params.pose == "burpee":
        return _template_burpee(params) * scale
    if params.pose == "stand":
        if params.split_ratio is not None:
            P = _template_split(params.squat, params.split_ratio, params.front_leg)
        else:
            P = _template(params.squat, params.stance_width_ratio, params.valgus)
        return P * scale
    if params.pose == "pushup" and (params.support != "floor" or params.hand_width_ratio is not None
                                    or params.height_m is not None):
        return _template_pushup_support(params.depth, params.sag_deg, params.support,
                                        params.support_height_m, params.feet_to_wall_m,
                                        params.hand_width_ratio, scale)
    return _template_prone(params.pose, params.depth, params.sag_deg) * scale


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
    P = _pose_points(params)
    M = roll_matrix(params.roll_deg) @ isb_to_camera(params.yaw_deg)
    projected = P @ M.T
    world = projected
    if params.pose in ("burpee", "jack"):
        world = projected - (projected[J.hip_left] + projected[J.hip_right]) / 2

    cam = projected + np.array([0.0, params.cam_height_m, params.distance_m])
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


def plank_sag(t: float, events) -> float:
    """sag_events = [[開始秒, 持續秒, 度數], ...]：在事件期間身體線偏折到該度數（前後各 0.15 s 斜坡）。
    + = 塌腰、− = 翹臀；事件之外為 0（完美直線）。"""
    for start, dur, deg in events or ():
        ramp = 0.15
        if start - ramp <= t <= start + dur + ramp:
            k = min(1.0, (t - (start - ramp)) / ramp, (start + dur + ramp - t) / ramp)
            return float(deg) * max(0.0, k)
    return 0.0


def motion_params(motion: str, base: RigParams, t: float, period_s: float = 2.5,
                  depths: tuple[float, ...] | list[float] = (1.0,), stand_s: float = 0.0,
                  sag_events=(), valgus_events=()) -> RigParams:
    """依時間產生動作參數。

    squat ：先站 stand_s 秒，之後每 period_s 一下；第 k 下的深度 = depths[k % len(depths)]
            （1.0 ≈ 膝角 75°，0.45 ≈ 膝角 133° 的半程）。
    pushup：先撐在頂端 stand_s 秒，之後同上（1.0 ≈ 肘角 60°，0.45 ≈ 肘角 125°）。
    plank ：前臂棒式，身體線偏折由 sag_events 決定（見 plank_sag()）。
    v1：sag_events 也套用在伏地挺身（PU_SAG 測試）；valgus_events = [[開始秒, 持續秒, 下降比例], ...]
        套用在深蹲（SQ_VALGUS 測試）。事件之外沿用 base 的 sag_deg / valgus。
    turn  ：原地轉一圈（12 秒），W1 驗收用。
    idle  ：不動。
    """
    from dataclasses import replace

    if motion in ("leg_raise", "jack", "burpee"):
        elapsed = max(0.0, t - stand_s)
        k = int(elapsed // period_s)
        phase = (elapsed % period_s) / period_s
        d = float(depths[k % len(depths)])
        return replace(base, pose=motion, cycle=phase,
                       depth=d if motion == "burpee" else d * (0.5 - 0.5 * np.cos(2 * np.pi * phase)),
                       cycle_side="left" if k % 2 == 0 else "right")
    if motion == "pushup":
        if t < stand_s:
            return replace(base, pose="pushup", depth=0.0)
        k = int((t - stand_s) // period_s)
        phase = ((t - stand_s) % period_s) / period_s
        d = float(depths[k % len(depths)])
        sag = plank_sag(t, sag_events) if sag_events else base.sag_deg
        return replace(base, pose="pushup", depth=d * (0.5 - 0.5 * np.cos(2 * np.pi * phase)),
                       sag_deg=sag)
    if motion == "plank":
        return replace(base, pose="plank", sag_deg=plank_sag(t, sag_events))
    if motion == "squat":
        vg = plank_sag(t, valgus_events) if valgus_events else base.valgus
        if t < stand_s:
            return replace(base, squat=0.0, valgus=vg)
        k = int((t - stand_s) // period_s)
        phase = ((t - stand_s) % period_s) / period_s
        d = float(depths[k % len(depths)])
        return replace(base, squat=d * (0.5 - 0.5 * np.cos(2 * np.pi * phase)), valgus=vg)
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



def _template_leg_raise(params: RigParams) -> np.ndarray:
    """Supine torso with a fixed hip/shoulder line and lifted legs."""
    standing = _template(0.)
    # Rotate standing coordinates to face upward, shoulder to the right.
    P = np.stack([standing[:, 1], standing[:, 0], standing[:, 2]], axis=1)
    d = float(np.clip(params.depth, 0, 1))
    for side, sign in (("left", -1), ("right", 1)):
        hip = P[getattr(J, f"hip_{side}")]
        active = params.leg_mode != "single" or side == params.cycle_side
        theta = np.radians(84 * d if active else 0.)
        thigh = np.array([-np.cos(theta), np.sin(theta), 0.])
        knee = hip + THIGH * thigh
        bend = np.radians(75 if params.leg_mode == "bent" else 0.)
        shank_theta = theta - bend
        shin = np.array([-np.cos(shank_theta), np.sin(shank_theta), 0.])
        # Bent-knee version starts with thighs already slightly raised so the
        # shins can remain bent without intersecting the floor in the demo.
        if params.leg_mode == "bent":
            theta = np.radians(40 + 44 * d)
            thigh = np.array([-np.cos(theta), np.sin(theta), 0.])
            knee = hip + THIGH * thigh
            shank_theta = theta - np.radians(75)
            shin = np.array([-np.cos(shank_theta), np.sin(shank_theta), 0.])
        ankle = knee + SHANK * shin
        P[getattr(J, f"knee_{side}")] = knee
        P[getattr(J, f"ankle_{side}")] = ankle
        P[getattr(J, f"heel_{side}")] = ankle + [-.04, -.04, 0]
        P[getattr(J, f"foot_index_{side}")] = ankle + [-.11, .02, .01 * sign]
        sh = P[getattr(J, f"shoulder_{side}")]
        elbow = sh + [-UPPER_ARM, -.02, sign*.045]
        wrist = elbow + [-FOREARM, 0, sign*.04]
        P[getattr(J, f"elbow_{side}")] = elbow
        P[getattr(J, f"wrist_{side}")] = wrist
        finger = 17 if side == "left" else 18
        P[finger] = P[finger+2] = P[finger+4] = wrist + [-.04, 0, 0]
    return P


def _template_jack(params: RigParams) -> np.ndarray:
    """Open and closed jumping/stepping jack shapes."""
    P = _template(0.)
    d = float(np.clip(params.depth, 0, 1))
    mode = params.jack_mode
    for side, sign in (("left", -1), ("right", 1)):
        # Both legs travel symmetrically in a jack; only the stepping leg moves
        # in a step jack. Cross jacks close with crossed ankles and wrists.
        active = mode != "step" or side == params.cycle_side
        leg_angle = np.radians(25 * d if active else 0.)
        knee = P[getattr(J, f"hip_{side}")] + THIGH * np.array([0, -np.cos(leg_angle), sign*np.sin(leg_angle)])
        ankle = knee + SHANK * np.array([0, -np.cos(leg_angle), sign*np.sin(leg_angle)])
        if mode == "cross":
            ankle[2] -= sign * .22 * (1-d)
            knee[2] -= sign * .10 * (1-d)
        P[getattr(J, f"knee_{side}")] = knee
        P[getattr(J, f"ankle_{side}")] = ankle
        P[getattr(J, f"heel_{side}")] = ankle + [-.06, -.05, 0]
        P[getattr(J, f"foot_index_{side}")] = ankle + [.16, -.06, 0]
        sh = P[getattr(J, f"shoulder_{side}")]
        a = np.radians(155 * d)
        direction = np.array([0., -np.cos(a), sign*np.sin(a)])
        elbow = sh + UPPER_ARM * direction
        wrist = elbow + FOREARM * direction
        if mode == "cross":
            closed_el = sh + [.12, -.13, -sign*.18]
            closed_wr = closed_el + [.14, 0., -sign*.24]
            elbow = (1-d)*closed_el + d*elbow
            wrist = (1-d)*closed_wr + d*wrist
        P[getattr(J, f"elbow_{side}")] = elbow
        P[getattr(J, f"wrist_{side}")] = wrist
        finger = 17 if side == "left" else 18
        P[finger] = P[finger+2] = P[finger+4] = wrist
    # Keep floor height stable while the stance changes.
    ground = min(P[J.ankle_left,1], P[J.ankle_right,1])
    P[:,1] += -(THIGH + SHANK) - ground
    if mode != "step":
        P[:,1] += .12 * (np.sin(2*np.pi*params.cycle) ** 8)
    return P


def _floor_anchored(P: np.ndarray) -> np.ndarray:
    Q = P.copy()
    # Feet/heels in standing or prone point to ground.
    floor = min(Q[J.foot_index_left,1], Q[J.foot_index_right,1],
                Q[J.heel_left,1], Q[J.heel_right,1])
    Q[:,1] -= floor + THIGH + SHANK + .06
    return Q


def _template_burpee(params: RigParams) -> np.ndarray:
    """Continuous standing -> hands-down crouch -> plank -> return -> jump rig."""
    stand = _floor_anchored(_template(0.))
    crouch = _floor_anchored(_template(1.))
    # Hands beside the feet, elbows bent, both feet underneath the hips.
    for side in ("left", "right"):
        wr = crouch[getattr(J, f"ankle_{side}")].copy() + [.23, -.06, 0]
        sh = crouch[getattr(J, f"shoulder_{side}")]
        crouch[getattr(J, f"wrist_{side}")] = wr
        crouch[getattr(J, f"elbow_{side}")] = (wr+sh)/2 + [-.07, 0, 0]
        f = 17 if side == "left" else 18
        crouch[f] = crouch[f+2] = crouch[f+4] = wr
    plank = _floor_anchored(_template_prone("pushup", 0, 0))
    low = _floor_anchored(_template_prone("pushup", 1, 0))
    # Align hands across crouch and plank (feet move, not camera).
    shift = crouch[J.wrist_left,0] - plank[J.wrist_left,0]
    plank[:,0] += shift
    low[:,0] += shift
    jump = stand.copy()
    jump[:,1] += .19
    for side in ("left", "right"):
        sh = jump[getattr(J, f"shoulder_{side}")]
        jump[getattr(J, f"elbow_{side}")] = sh + [0, UPPER_ARM, 0]
        jump[getattr(J, f"wrist_{side}")] = sh + [0, UPPER_ARM+FOREARM, 0]
        f = 17 if side == "left" else 18
        jump[f] = jump[f+2] = jump[f+4] = jump[getattr(J, f"wrist_{side}")]
    if params.depth < .8:
        # A shallow attempt never extends to the plank.
        seq = [(0.,stand),(.24,crouch),(.55,crouch),(.8,stand),(1.,stand)]
    elif params.burpee_mode == "pushup":
        seq = [(0.,stand),(.08,crouch),(.17,crouch),(.25,plank),(.34,plank),
               (.44,low),(.51,low),(.60,plank),(.67,plank),(.75,crouch),
               (.83,crouch),(.90,stand),(.95,jump),(1.,stand)]
    else:
        seq = [(0.,stand),(.12,crouch),(.21,crouch),(.32,plank),(.48,plank),
               (.60,crouch),(.69,crouch),(.80,stand),(.85,stand)]
        seq += [(1.,stand)] if params.burpee_mode == "no_jump" else [(.92,jump),(1.,stand)]
    for (a,A),(b,B) in zip(seq,seq[1:], strict=False):
        if params.cycle <= b:
            q = (params.cycle-a)/(b-a)
            return (1-q)*A + q*B
    return stand
