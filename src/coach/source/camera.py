"""Windows 原生攝影機來源，含自動 fallback（W1 修正版）。

為什麼需要 fallback（您的筆電實測）：
    VIDEOIO(DSHOW): backend is generally available but can't be used to capture by index
  AMD Ryzen AI / Intel Core Ultra 世代的筆電內建鏡頭多半是 MIPI 鏡頭，經由 Windows
  「Camera Frame Server」以 Media Foundation（MSMF）暴露，DirectShow 根本看不到它。
  USB webcam（UVC）則兩種 API 通常都看得到。所以預設順序是 MSMF → DSHOW。

開啟策略（config: source.camera）：
    api:   auto | msmf | dshow | any      auto = Windows 上依序試 msmf、dshow
    index: auto | <int>                   auto = 從 0 掃到 max_index-1，第一個「真的讀得到畫面」者勝
                                          → 內建鏡頭（通常 index 0）優先，失敗自動換 USB
    prefer_external: true                 掃描順序反過來（USB 優先），Demo 架三腳架時用
「讀得到畫面」的定義：warmup 期間至少拿到一張影格，且不是全黑（全黑 = 隱私開關/快門/權限）。
若只能拿到全黑影格，回報 black_frames 而不是假裝成功。

其他：
* 背景執行緒持續 grab，主執行緒永遠只拿最新一張（舊影格直接丟）。
* ts 取 grab 完成當下的 perf_counter；frame_idx 為擷取端連號，跳號 = 主迴圈跟不上。
* OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0：MSMF 開啟常要 5–20 秒，這個開關是已知的加速法，
  必須在 import cv2 之前設定。
"""

from __future__ import annotations

import os

os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

import contextlib  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from collections.abc import Iterator  # noqa: E402
from dataclasses import asdict, dataclass, field  # noqa: E402

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from coach.core.registry import FRAME_SOURCES  # noqa: E402
from coach.source.base import RawFrame, SourceMeta  # noqa: E402

_API = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "any": cv2.CAP_ANY}
BLACK_LUMA = 4.0


@contextlib.contextmanager
def quiet_opencv():
    """逐一嘗試「預期會失敗」的組合時，關掉 OpenCV 的 WARN/ERROR 洗版；失敗原因由 OpenAttempt 記錄。"""
    try:
        lg = cv2.utils.logging
        prev = lg.getLogLevel()
        lg.setLogLevel(lg.LOG_LEVEL_SILENT)
    except Exception:  # 舊版 OpenCV 沒有 utils.logging
        yield
        return
    try:
        yield
    finally:
        lg.setLogLevel(prev)


def candidate_apis(api: str) -> list[str]:
    if sys.platform != "win32":
        return ["any"]                                   # Linux CI / Colab
    if api == "auto":
        return ["msmf", "dshow"]
    return [api]


def candidate_indices(index: int | str, max_index: int, prefer_external: bool) -> list[int]:
    if index != "auto":
        return [int(index)]
    order = list(range(max_index))
    return order[::-1] if prefer_external else order


@dataclass
class OpenAttempt:
    index: int
    api: str
    fourcc_requested: str | None
    ok: bool = False
    reason: str = ""                  # ok | not_opened | no_frames | black_frames | error:<msg>
    open_ms: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    fourcc: str = "?"
    backend: str = ""
    mean_luma: float | None = None

    def short(self) -> str:
        if self.ok:
            return (f"index={self.index} api={self.api}: OK {self.width}x{self.height}"
                    f"@{self.fps:.0f} {self.fourcc} luma={self.mean_luma:.0f} "
                    f"({self.open_ms:.0f} ms)")
        return f"index={self.index} api={self.api} fourcc={self.fourcc_requested}: {self.reason}"


def _fourcc_str(cap: cv2.VideoCapture) -> str:
    code = int(cap.get(cv2.CAP_PROP_FOURCC))
    if not code:
        return "?"
    s = "".join(chr((code >> 8 * i) & 0xFF) for i in range(4))
    return s if s.isprintable() else "?"


def negotiated(cap: cv2.VideoCapture) -> dict:
    """相機實際接受的設定（常常與要求的不同，例如要 720p30 給你 720p15）。"""
    return {"width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
            "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            "fps": float(cap.get(cv2.CAP_PROP_FPS)), "fourcc": _fourcc_str(cap),
            "backend": cap.getBackendName()}


def try_open(index: int, api: str, width: int, height: int, fps: int, fourcc: str | None,
             warmup_s: float = 3.0, capture_factory=cv2.VideoCapture
             ) -> tuple[cv2.VideoCapture | None, OpenAttempt, np.ndarray | None]:
    """開一次並「真的讀到影格」才算成功。回傳 (cap 或 None, 紀錄, 最後一張影格)。"""
    att = OpenAttempt(index=index, api=api, fourcc_requested=fourcc)
    t0 = time.perf_counter()
    try:
        cap = capture_factory(index, _API[api])
    except Exception as e:  # 少數驅動在 open 時直接丟例外
        att.reason = f"error:{e.__class__.__name__}"
        return None, att, None
    if not cap.isOpened():
        att.reason = "not_opened"
        cap.release()
        return None, att, None
    if fourcc:
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc))  # 先設 FOURCC 再設尺寸
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    frame = None
    deadline = time.perf_counter() + warmup_s
    n_ok = 0
    while time.perf_counter() < deadline and n_ok < 5:   # 前幾張常是黑的（自動曝光還沒收斂）
        ok, f = cap.read()
        if ok and f is not None:
            frame, n_ok = f, n_ok + 1
    att.open_ms = (time.perf_counter() - t0) * 1000.0
    if frame is None:
        att.reason = "no_frames"
        cap.release()
        return None, att, None
    info = negotiated(cap)
    att.width, att.height, att.fps = info["width"], info["height"], info["fps"]
    att.fourcc, att.backend = info["fourcc"], info["backend"]
    att.mean_luma = float(np.mean(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)))
    if att.mean_luma < BLACK_LUMA:
        att.reason = "black_frames"
        cap.release()
        return None, att, frame
    att.ok, att.reason = True, "ok"
    return cap, att, frame


class CameraOpenError(RuntimeError):
    def __init__(self, attempts: list[OpenAttempt]):
        self.attempts = attempts
        lines = "\n  ".join(a.short() for a in attempts) or "(no attempts)"
        hint = ("hints: close other apps using the camera (Teams/LINE/browser); "
                "Settings > Privacy & security > Camera > allow desktop apps; "
                "check the physical shutter / camera hotkey; "
                "run: uv run python tools/camera_probe.py")
        if any(a.reason == "black_frames" for a in attempts):
            hint = "frames are black -> privacy shutter, camera hotkey or privacy setting. " + hint
        super().__init__(f"no usable camera. attempts:\n  {lines}\n{hint}")


def open_camera(c, capture_factory=cv2.VideoCapture
                ) -> tuple[cv2.VideoCapture, OpenAttempt, list[OpenAttempt]]:
    """依 config 的 api / index 策略逐一嘗試；全部失敗時丟 CameraOpenError（含每次嘗試的原因）。"""
    attempts: list[OpenAttempt] = []
    with quiet_opencv():
        return _open_camera(c, capture_factory, attempts)


def _open_camera(c, capture_factory, attempts):
    for idx in candidate_indices(c.index, c.max_index, c.prefer_external):
        for api in candidate_apis(c.api):
            for fourcc in ([c.fourcc, None] if c.fourcc else [None]):   # MJPG 不行就退回預設格式
                cap, att, _ = try_open(idx, api, c.width, c.height, c.fps, fourcc,
                                       c.warmup_s, capture_factory)
                attempts.append(att)
                if cap is not None:
                    return cap, att, attempts
                if att.reason in ("not_opened", "black_frames") or att.reason.startswith("error"):
                    break                       # 換 fourcc 也不會有幫助
    raise CameraOpenError(attempts)


@FRAME_SOURCES.register("camera")
class CameraSource:
    def __init__(self, cfg, **_):
        c = cfg.camera
        self._cap, self.chosen, self.attempts = open_camera(c)
        self.actual = asdict(self.chosen)
        self._meta = SourceMeta(name=f"camera:{self.chosen.index}:{self.chosen.api}",
                                fps=self.chosen.fps or c.fps,
                                width=self.chosen.width, height=self.chosen.height)
        self._lock = threading.Condition()
        self._latest: RawFrame | None = None
        self._last_yielded = -1
        self._stop = threading.Event()
        self.n_grabbed = 0
        self.n_failed = 0
        self._t = threading.Thread(target=self._grab_loop, name="camera-grab", daemon=True)
        self._t.start()

    @property
    def meta(self) -> SourceMeta:
        return self._meta

    def _grab_loop(self) -> None:
        idx = 0
        consecutive_fail = 0
        while not self._stop.is_set():
            try:
                ok, frame = self._cap.read()
            except (cv2.error, OSError):
                ok, frame = False, None
            ts = time.perf_counter()
            if not ok or frame is None:
                self.n_failed += 1
                consecutive_fail += 1
                if consecutive_fail > 50:          # 鏡頭被拔掉或被別的程式搶走
                    self._stop.set()
                    with self._lock:
                        self._lock.notify_all()
                time.sleep(0.005)
                continue
            consecutive_fail = 0
            with self._lock:
                self._latest = RawFrame(ts=ts, bgr=frame, frame_idx=idx)
                self._lock.notify_all()
            idx += 1
            self.n_grabbed = idx

    def __iter__(self) -> Iterator[RawFrame]:
        last_frame = time.monotonic()
        while not self._stop.is_set():
            with self._lock:
                self._lock.wait_for(
                    lambda: self._stop.is_set() or (
                        self._latest is not None and self._latest.frame_idx > self._last_yielded),
                    timeout=1.0)
                fr = self._latest
            if fr is None or fr.frame_idx <= self._last_yielded:
                # A hung driver can block read() without returning a failure.
                # Let EngineService report loss/retry instead of hanging the UI forever.
                if time.monotonic() - last_frame >= 5:
                    return
                continue
            last_frame = time.monotonic()
            self._last_yielded = fr.frame_idx
            yield fr

    def close(self) -> None:
        self._stop.set()
        with self._lock:
            self._lock.notify_all()
        self._t.join(timeout=1.0)
        self._cap.release()


@dataclass
class ProbeResult:
    attempts: list[OpenAttempt] = field(default_factory=list)
    thumbnails: dict[str, np.ndarray] = field(default_factory=dict)


def probe_cameras(max_index: int = 4, apis: list[str] | None = None, width: int = 1280,
                  height: int = 720, fps: int = 30, fourcc: str | None = "MJPG",
                  warmup_s: float = 3.0) -> ProbeResult:
    """所有 index × api 組合都試一次（camera_probe / env_report 用）。"""
    res = ProbeResult()
    apis = apis or candidate_apis("auto")
    with quiet_opencv():
        _probe(res, max_index, apis, width, height, fps, fourcc, warmup_s)
    return res


def _probe(res, max_index, apis, width, height, fps, fourcc, warmup_s) -> None:
    for i in range(max_index):
        for api in apis:
            cap, att, frame = try_open(i, api, width, height, fps, fourcc, warmup_s)
            if cap is None and att.reason == "no_frames" and fourcc:
                cap, att, frame = try_open(i, api, width, height, fps, None, warmup_s)
            res.attempts.append(att)
            if frame is not None:
                res.thumbnails[f"{i}:{api}"] = cv2.resize(frame, (320, 180))
            if cap is not None:
                cap.release()
