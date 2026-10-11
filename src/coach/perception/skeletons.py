"""骨架具名索引（附錄B §5）——這是 src/ 中唯一允許出現關節數字索引的檔案。

    J = joints(frame.skeleton)
    hip_l = frame.kp3d[J.hip_left]      # ✅
    hip_l = frame.kp3d[23]              # ❌ tests/test_contracts.py 會擋

左右約定：left/right 一律指「受試者本人的」左右（解剖學約定），與畫面左右無關。
MediaPipe、COCO、Halpe 皆採此約定。送進模型的影像絕對不可預先水平翻轉，
否則所有 left/right 標籤會整批對調（鏡像只允許發生在「顯示」階段）。
"""

from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Joints:
    nose: int
    shoulder_left: int
    shoulder_right: int
    elbow_left: int
    elbow_right: int
    wrist_left: int
    wrist_right: int
    hip_left: int
    hip_right: int
    knee_left: int
    knee_right: int
    ankle_left: int
    ankle_right: int
    ear_left: int | None = None
    ear_right: int | None = None
    heel_left: int | None = None
    heel_right: int | None = None
    foot_index_left: int | None = None   # MediaPipe foot_index ≈ Halpe big toe
    foot_index_right: int | None = None
    n_joints: int = 0

    def available(self) -> set[str]:
        return {f.name for f in fields(self)
                if f.name != "n_joints" and getattr(self, f.name) is not None}


MEDIAPIPE33 = Joints(
    nose=0,
    ear_left=7, ear_right=8,
    shoulder_left=11, shoulder_right=12,
    elbow_left=13, elbow_right=14,
    wrist_left=15, wrist_right=16,
    hip_left=23, hip_right=24,
    knee_left=25, knee_right=26,
    ankle_left=27, ankle_right=28,
    heel_left=29, heel_right=30,
    foot_index_left=31, foot_index_right=32,
    n_joints=33,
)

COCO17 = Joints(
    nose=0,
    ear_left=3, ear_right=4,
    shoulder_left=5, shoulder_right=6,
    elbow_left=7, elbow_right=8,
    wrist_left=9, wrist_right=10,
    hip_left=11, hip_right=12,
    knee_left=13, knee_right=14,
    ankle_left=15, ankle_right=16,
    n_joints=17,                       # 無足部細點：heel / foot_index 皆為 None
)

HALPE26 = Joints(                      # RTMPose 的 26 點選項（W8 可能用到）
    nose=0,
    ear_left=3, ear_right=4,
    shoulder_left=5, shoulder_right=6,
    elbow_left=7, elbow_right=8,
    wrist_left=9, wrist_right=10,
    hip_left=11, hip_right=12,
    knee_left=13, knee_right=14,
    ankle_left=15, ankle_right=16,
    foot_index_left=20, foot_index_right=21,   # big toe
    heel_left=24, heel_right=25,
    n_joints=26,
)

_TABLE: dict[str, Joints] = {
    "mediapipe33": MEDIAPIPE33,
    "coco17": COCO17,
    "halpe26": HALPE26,
}

# 疊圖用的骨架連線（以名稱表示，不寫索引）
EDGES: tuple[tuple[str, str], ...] = (
    ("shoulder_left", "shoulder_right"),
    ("hip_left", "hip_right"),
    ("shoulder_left", "hip_left"), ("shoulder_right", "hip_right"),
    ("shoulder_left", "elbow_left"), ("elbow_left", "wrist_left"),
    ("shoulder_right", "elbow_right"), ("elbow_right", "wrist_right"),
    ("hip_left", "knee_left"), ("knee_left", "ankle_left"),
    ("hip_right", "knee_right"), ("knee_right", "ankle_right"),
    ("ankle_left", "heel_left"), ("heel_left", "foot_index_left"),
    ("ankle_left", "foot_index_left"),
    ("ankle_right", "heel_right"), ("heel_right", "foot_index_right"),
    ("ankle_right", "foot_index_right"),
)

# 左右成對（鏡像測試、左右融合用）
PAIRS: tuple[tuple[str, str], ...] = tuple(
    (f"{base}_left", f"{base}_right")
    for base in ("ear", "shoulder", "elbow", "wrist", "hip", "knee", "ankle",
                 "heel", "foot_index")
)


def joints(skeleton: str) -> Joints:
    if skeleton not in _TABLE:
        raise KeyError(f"unknown skeleton '{skeleton}'. Known: {sorted(_TABLE)}")
    return _TABLE[skeleton]


def requires(skeleton: str, *names: str) -> bool:
    """偵測器用：此骨架是否提供全部指定關節？不提供就安靜跳過，不要猜。"""
    J = joints(skeleton)
    return all(getattr(J, n, None) is not None for n in names)


def edges_for(skeleton: str) -> list[tuple[int, int]]:
    J = joints(skeleton)
    out = []
    for a, b in EDGES:
        ia, ib = getattr(J, a), getattr(J, b)
        if ia is not None and ib is not None:
            out.append((ia, ib))
    return out


def lr_swap_permutation(skeleton: str) -> list[int]:
    """把 left/right 對調的索引排列。用於鏡像一致性測試與（未來）資料增強。"""
    J = joints(skeleton)
    perm = list(range(J.n_joints))
    for a, b in PAIRS:
        ia, ib = getattr(J, a), getattr(J, b)
        if ia is not None and ib is not None:
            perm[ia], perm[ib] = ib, ia
    return perm
