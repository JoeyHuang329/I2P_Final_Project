"""Tier-1 backend 介面。

相對附錄B 的改動：infer() 收 RawFrame（而不是 bgr, ts），
因為 backend 需要 frame_idx（錄影對齊）與影像尺寸（等比例座標），
而 synthetic backend 需要 truth。這讓三種需求都不必再改簽章。
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from coach.perception.types import PoseFrame
from coach.source.base import RawFrame


class PoseBackend(ABC):
    skeleton: str = "mediapipe33"

    @abstractmethod
    def infer(self, raw: RawFrame) -> PoseFrame: ...

    @abstractmethod
    def declares(self) -> set[str]:
        """此 backend 提供的感知能力（給 PerceptionCapabilities.probe）。"""

    def allow_relock(self, allowed: bool) -> None:  # noqa: B027
        """這一組還沒有任何成績時為 True：主角跟丟後可以重新鎖定畫面中唯一的人。沒有主角鎖定的 backend 不用理會。"""

    def release_subject(self) -> None:  # noqa: B027
        """使用者按了「重新鎖定我」：忘記目前的主角，重新鎖定畫面中唯一的人。沒有主角鎖定的 backend 不用理會。"""

    def close(self) -> None:  # noqa: B027  （刻意的空預設）
        pass
