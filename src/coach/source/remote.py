"""手機鏡頭來源（v4 W1；docs/v4/E01）：手機跑 MediaPipe，只把骨架送過來，這裡沒有影像。

三個零件：

    parse_landmarks()  協定 JSON → 驗證過的骨架（壞資料丟 ValueError，絕不往引擎裡送）
    RemoteChannel      WebSocket 執行緒 push、引擎執行緒 pop 的佇列。放在 EngineService，
                       手機重連、來源重開都沿用同一個，所以同一組的計數不會斷
    RemoteSource       把佇列變成一般的 FrameSource；超過 stall_s 沒資料就結束迭代，
                       由 EngineService._frames 走既有的「鏡頭重試」流程

★ 時間戳 = 手機擷取時間 + 固定偏移。偏移只在每次 hello 之後的第一幀決定，之後不變。
  不用「到達時間」：網路卡住 0.6 秒時，積著的幀會同一瞬間到達，動作的時間軸被壓扁，
  離心／向心時間與最小停留全部量錯（tests/test_remote_source.py 有重現）。
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np

from coach.core.registry import FRAME_SOURCES
from coach.perception.skeletons import MEDIAPIPE33
from coach.perception.types import PoseFrame
from coach.source.base import RawFrame, SourceMeta

SKELETON = "mediapipe33"
MIN_SIDE, MAX_SIDE = 160, 4096      # 影像邊長的合理範圍（畫布依此配置記憶體）
COORD_LIMIT = 5.0                   # 正規化座標可以略超出畫面，但不能大到讓繪圖溢位
WORLD_LIMIT = 10.0                  # 公尺
MIN_STEP_S = 1e-3                   # 重連後第一幀至少比上一幀晚這麼多


@dataclass(frozen=True)
class Landmarks:
    """一則 lm 訊息。kp2d 為 None 代表這一幀沒有偵測到人。"""

    t: float                        # 手機時鐘（秒）
    kp2d: np.ndarray | None
    vis: np.ndarray | None
    kp3d: np.ndarray | None
    luma: float | None


def _number(v, lo: float, hi: float, what: str) -> float:
    if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi:
        raise ValueError(f"bad {what}")
    return float(v)


def _points(v, limit: float, what: str) -> np.ndarray:
    try:
        a = np.asarray(v, dtype=np.float64)
    except (TypeError, ValueError, OverflowError) as e:
        raise ValueError(f"bad {what}") from e
    if a.shape != (MEDIAPIPE33.n_joints, 3) or not np.isfinite(a).all() or np.abs(a).max() > limit:
        raise ValueError(f"bad {what}")
    return a


def parse_size(msg: dict) -> tuple[int, int]:
    """hello 訊息的影像尺寸。"""
    return (int(_number(msg.get("w"), MIN_SIDE, MAX_SIDE, "w")),
            int(_number(msg.get("h"), MIN_SIDE, MAX_SIDE, "h")))


def parse_landmarks(msg: dict) -> Landmarks:
    t = _number(msg.get("ts"), 0.0, 1e13, "ts") / 1000.0
    luma = msg.get("luma")
    luma = None if luma is None else _number(luma, 0.0, 255.0, "luma")
    if msg.get("k") is None:
        return Landmarks(t, None, None, None, luma)
    k = _points(msg["k"], COORD_LIMIT, "k")
    w3 = msg.get("w3")
    return Landmarks(t, k[:, :2], np.clip(k[:, 2], 0.0, 1.0),
                     None if w3 is None else _points(w3, WORLD_LIMIT, "w3"), luma)


class RemoteChannel:
    """手機 → 引擎的骨架佇列。push 端是網頁的事件迴圈，pop 端是引擎執行緒。"""

    def __init__(self, cfg, clock: Callable[[], float] = time.perf_counter):
        self.cfg = cfg
        self.clock = clock
        self._cv = threading.Condition()
        self._q: deque[RawFrame] = deque()
        self.heard = 0.0                         # 最後一次收到這位使用者的手機資料（monotonic）
        self._owner = 0                          # 目前有效的連線；新連線的 hello 會接手
        self._next_id = 0
        self._offset: float | None = None        # 手機時鐘 → perf_counter；None = 等下一幀決定
        self._last_ts: float | None = None
        self._idx = 0
        self.size: tuple[int, int] | None = None
        self.dropped = 0

    # ─────────────── WebSocket 端 ───────────────
    def new_connection(self) -> int:
        with self._cv:
            self._next_id += 1
            return self._next_id

    def hello(self, conn: int, size: tuple[int, int]) -> None:
        with self._cv:
            self._owner = conn
            self.heard = time.monotonic()
            self.size = size
            self._offset = None

    def owns(self, conn: int) -> bool:
        return self._owner == conn

    def push(self, conn: int, lm: Landmarks) -> bool:
        """放進一幀。連線已被取代、或時間沒有前進（重複送）→ 丟掉並回傳 False。"""
        with self._cv:
            if conn != self._owner or self.size is None:
                return False
            self.heard = time.monotonic()
            if self._offset is None:
                offset = self.clock() - lm.t
                if self._last_ts is not None:    # 兩次連線的延遲不同，新偏移可能讓時間倒退
                    offset = max(offset, self._last_ts + MIN_STEP_S - lm.t)
                self._offset = offset
            ts = lm.t + self._offset
            if self._last_ts is not None and ts <= self._last_ts:
                return False
            if self._last_ts is not None and ts - self._last_ts > self.cfg.gap_s:
                # 這段時間真的沒有資料（斷線、手機切到背景）。補一張「沒看到人」，
                # 讓 FSM 把做到一半的那一下記成 LOST_TRACKING，而不是接著算。
                self._append(ts - MIN_STEP_S / 2, Landmarks(lm.t, None, None, None, lm.luma))
            self._append(ts, lm)
            self._last_ts = ts
            self._cv.notify_all()
            return True

    def _append(self, ts: float, lm: Landmarks) -> None:
        if len(self._q) >= self.cfg.queue_size:
            self._q.popleft()
            self.dropped += 1
        if lm.kp2d is None:
            pose = PoseFrame.empty(ts, MEDIAPIPE33.n_joints, SKELETON, self.size, self._idx, "remote")
        else:
            pose = PoseFrame(ts=ts, kp2d=lm.kp2d, vis=lm.vis, skeleton=SKELETON, ok=True,
                             image_wh=self.size, kp3d=lm.kp3d, frame_idx=self._idx, backend="remote")
        self._q.append(RawFrame(ts=ts, bgr=None, frame_idx=self._idx, pose=pose, luma=lm.luma))
        self._idx += 1

    # ─────────────── 引擎端 ───────────────
    def pending(self) -> int:
        return len(self._q)

    def clear(self) -> None:
        """新的一組開始：丟掉開始之前積著的幀（時鐘偏移保留）。"""
        with self._cv:
            self._q.clear()

    def pop(self, timeout: float) -> RawFrame | None:
        with self._cv:
            if not self._q:
                self._cv.wait(timeout)
            return self._q.popleft() if self._q else None


@FRAME_SOURCES.register("remote")
class RemoteSource:
    POLL_S = 0.1                                 # 等資料時多久看一次停止旗標

    def __init__(self, cfg, channel: RemoteChannel | None = None,
                 stop: threading.Event | None = None, **_):
        if channel is None:
            raise ValueError("source.kind=remote needs the web app: uv run python -m coach.web")
        self.cfg = cfg.remote
        self.channel = channel
        self._stop = stop or threading.Event()

    @property
    def meta(self) -> SourceMeta:
        w, h = self.channel.size or (self.cfg.width, self.cfg.height)
        return SourceMeta(name="remote:phone", fps=self.cfg.fps, width=w, height=h, skeleton=SKELETON)

    def __iter__(self) -> Iterator[RawFrame]:
        last = time.monotonic()
        while not self._stop.is_set():
            raw = self.channel.pop(min(self.POLL_S, self.cfg.stall_s))
            if raw is not None:
                yield raw
                last = time.monotonic()
            elif time.monotonic() - last >= self.cfg.stall_s:
                return

    def close(self) -> None: ...
