"""FrameSource 協定（附錄B §7）。

相對附錄B 的兩個小擴充（理由見 docs/NEEDS_FROM_YOU.md §B）：
* RawFrame 帶 frame_idx：錄影掉幀時用來對齊 video.mp4 與 tier1.npz（附錄C §4.1）。
* RawFrame 帶 truth：只有 synthetic 來源會填，讓測試擁有已知真值。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np


@dataclass(frozen=True)
class RawFrame:
    ts: float                       # 取得影格的時刻（time.perf_counter 秒；video 來源為影片時間）
    bgr: np.ndarray                 # (H, W, 3) uint8，永遠是「未翻轉」的原始影像
    frame_idx: int                  # 來源端的連號；跳號 = 掉幀
    truth: Any = None               # synthetic 來源的真值（PoseFrame + 參數），其他來源為 None

    @property
    def size(self) -> tuple[int, int]:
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
