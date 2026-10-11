"""Registry：名稱 → 類別，讓 config 字串變成物件（附錄B §2）。

    POSE_BACKENDS = Registry("pose_backend")

    @POSE_BACKENDS.register("mediapipe")
    class MediaPipeBackend: ...

    backend = POSE_BACKENDS.build(cfg.perception.tier1)

⚠ 裝飾器只在模組被 import 時執行。註冊表的填充一律靠各套件 __init__.py
  的「明確 import 清單」，不做目錄掃描魔法。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, TypeVar

T = TypeVar("T")


class Registry:
    def __init__(self, name: str, key_field: str = "backend"):
        self.name = name
        self.key_field = key_field
        self._items: dict[str, type] = {}

    def register(self, key: str) -> Callable[[type[T]], type[T]]:
        def deco(cls: type[T]) -> type[T]:
            if key in self._items:
                raise KeyError(f"{self.name}: '{key}' already registered by {self._items[key]}")
            self._items[key] = cls
            return cls

        return deco

    def key_of(self, cfg: Any) -> str:
        if isinstance(cfg, Mapping):
            return cfg[self.key_field]
        return getattr(cfg, self.key_field)

    def get(self, key: str) -> type:
        if key not in self._items:
            raise KeyError(f"{self.name}: unknown '{key}'. Registered: {self.keys()}")
        return self._items[key]

    def build(self, cfg: Any, **kwargs: Any) -> Any:
        """以 cfg 的 key_field 選類別，並把 cfg（與額外依賴）交給建構子。"""
        return self.get(self.key_of(cfg))(cfg, **kwargs)

    def keys(self) -> list[str]:
        return sorted(self._items)

    def __contains__(self, key: str) -> bool:
        return key in self._items


POSE_BACKENDS = Registry("pose_backend")
FINE_BACKENDS = Registry("fine_backend")          # W8：S1 / Tier-3
FRAME_SOURCES = Registry("frame_source", key_field="kind")
DETECTORS = Registry("detector", key_field="code")  # W4
