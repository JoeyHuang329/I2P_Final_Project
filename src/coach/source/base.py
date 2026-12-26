"""FrameSource 協定（附錄B §7）。

相對附錄B 的兩個小擴充（理由見 docs/NEEDS_FROM_YOU.md §B）：
* RawFrame 帶 frame_idx：錄影掉幀時用來對齊 video.mp4 與 tier1.npz（附錄C §4.1）。
* RawFrame 帶 truth：只有 synthetic 來源會填，讓測試擁有已知真值。
* v4：手機鏡頭只送骨架（bgr=None），改帶 pose 與 luma；用到 bgr 的地方都要能處理 None。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np

if TYPE_CHECKING:
    from coach.perception.types import PoseFrame


@dataclass(frozen=True)
class RawFrame:
    ts: float                       # 取得影格的時刻（time.perf_counter 秒；video 來源為影片時間）
    bgr: np.ndarray | None          # (H, W, 3) uint8，永遠是「未翻轉」的原始影像；None = 手機鏡頭
    frame_idx: int                  # 來源端的連號；跳號 = 掉幀
    truth: Any = None               # synthetic 來源的真值（PoseFrame + 參數），其他來源為 None
    pose: PoseFrame | None = None   # remote 來源：手機已經算好的骨架
    luma: float | None = None       # remote 來源：手機量的人體範圍平均亮度（0–255）

    @property
    def size(self) -> tuple[int, int]:
        if self.bgr is None:
            if self.pose is None:
                raise ValueError("frame has neither an image nor a pose")
            return self.pose.image_wh
        h, w = self.bgr.shape[:2]
        return (w, h)


@dataclass(frozen=True)
class SourceMeta:
    name: str
    fps: float
    width: int
    height: int
    camera_matrix: np.ndarray | None = None
    skeleton: str | None = None


class FrameSource(Protocol):
    def __iter__(self) -> Iterator[RawFrame]: ...
    @property
    def meta(self) -> SourceMeta: ...
    def close(self) -> None: ...
