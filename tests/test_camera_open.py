"""攝影機開啟策略（W1 修正）：不用真的攝影機，以假的 VideoCapture 模擬各種 Windows 狀況。

您的筆電實測：DSHOW 打不開內建鏡頭（MIPI 只走 MSMF）。這些測試確保
「MSMF 優先 → DSHOW 備援 → 換 index → 換 FOURCC」的順序與錯誤訊息都正確。
"""

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from coach.source import camera as cam


class FakeCapture:
    """behaviour[(index, api_name)] ∈ ok | closed | black | mjpg_no_frames | raise | no_frames"""

    API_NAME = {cv2.CAP_MSMF: "msmf", cv2.CAP_DSHOW: "dshow", cv2.CAP_ANY: "any"}

    def __init__(self, behaviour: dict, log: list):
        self.behaviour, self.log = behaviour, log

    def __call__(self, index, api):
        mode = self.behaviour.get((index, self.API_NAME[api]), "closed")
        self.log.append((index, self.API_NAME[api]))
        if mode == "raise":
            raise RuntimeError("driver exploded")
        return _Cap(mode)


class _Cap:
    def __init__(self, mode):
        self.mode, self.props, self.released = mode, {}, False

    def isOpened(self):
        return self.mode != "closed"

    def set(self, k, v):
        self.props[k] = v
        return True

    def get(self, k):
        return {cv2.CAP_PROP_FRAME_WIDTH: 1280, cv2.CAP_PROP_FRAME_HEIGHT: 720,
                cv2.CAP_PROP_FPS: 30.0, cv2.CAP_PROP_FOURCC: self.props.get(k, 0)}.get(k, 0)

    def getBackendName(self):
        return "FAKE"

    def read(self):
        if self.mode == "no_frames":
            return False, None
        if self.mode == "mjpg_no_frames" and self.props.get(cv2.CAP_PROP_FOURCC):
            return False, None
        luma = 0 if self.mode == "black" else 120
        return True, np.full((720, 1280, 3), luma, np.uint8)

    def release(self):
        self.released = True


def cfg(**kw):
    base = dict(index="auto", max_index=3, prefer_external=False, width=1280, height=720,
                fps=30, api="auto", fourcc="MJPG", warmup_s=0.05)
    return SimpleNamespace(**(base | kw))


@pytest.fixture
def win32(monkeypatch):
    monkeypatch.setattr(cam.sys, "platform", "win32")


def test_candidate_orders(win32):
    assert cam.candidate_apis("auto") == ["msmf", "dshow"]
    assert cam.candidate_apis("dshow") == ["dshow"]
    assert cam.candidate_indices("auto", 3, False) == [0, 1, 2]
    assert cam.candidate_indices("auto", 3, True) == [2, 1, 0]
    assert cam.candidate_indices(1, 3, False) == [1]


def test_non_windows_uses_any(monkeypatch):
    monkeypatch.setattr(cam.sys, "platform", "linux")
    assert cam.candidate_apis("auto") == ["any"]


def test_builtin_mipi_opens_via_msmf(win32):
    """您的情況：index 0 只有 MSMF 打得開。"""
    log = []
    f = FakeCapture({(0, "msmf"): "ok", (0, "dshow"): "closed"}, log)
    _, chosen, attempts = cam.open_camera(cfg(), f)
    assert (chosen.index, chosen.api, chosen.ok) == (0, "msmf", True)
    assert log == [(0, "msmf")]


def test_falls_back_to_dshow(win32):
    log = []
    f = FakeCapture({(0, "msmf"): "closed", (0, "dshow"): "ok"}, log)
    _, chosen, attempts = cam.open_camera(cfg(), f)
    assert chosen.api == "dshow"
    assert [a.reason for a in attempts] == ["not_opened", "ok"]


def test_black_builtin_falls_back_to_usb(win32):
    """內建鏡頭被隱私快門擋住（全黑）→ 自動換 index 1 的 USB webcam。"""
    f = FakeCapture({(0, "msmf"): "black", (0, "dshow"): "black", (1, "msmf"): "ok"}, [])
    _, chosen, attempts = cam.open_camera(cfg(), f)
    assert chosen.index == 1
    assert attempts[0].reason == "black_frames"


def test_prefer_external_tries_high_index_first(win32):
    log = []
    f = FakeCapture({(0, "msmf"): "ok", (2, "msmf"): "ok"}, log)
    _, chosen, _ = cam.open_camera(cfg(prefer_external=True), f)
    assert chosen.index == 2 and log[0] == (2, "msmf")


def test_mjpg_unsupported_retries_default_format(win32):
    f = FakeCapture({(0, "msmf"): "mjpg_no_frames"}, [])
    _, chosen, attempts = cam.open_camera(cfg(), f)
    assert chosen.ok and chosen.fourcc_requested is None
    assert [(a.fourcc_requested, a.reason) for a in attempts] == [("MJPG", "no_frames"),
                                                                    (None, "ok")]


def test_driver_exception_is_recorded_not_raised(win32):
    f = FakeCapture({(0, "msmf"): "raise", (0, "dshow"): "ok"}, [])
    _, chosen, attempts = cam.open_camera(cfg(), f)
    assert attempts[0].reason.startswith("error:") and chosen.api == "dshow"


def test_explicit_index_and_api(win32):
    log = []
    f = FakeCapture({(1, "dshow"): "ok"}, log)
    _, chosen, _ = cam.open_camera(cfg(index=1, api="dshow"), f)
    assert log == [(1, "dshow")] and chosen.index == 1


def test_all_fail_lists_every_attempt(win32):
    f = FakeCapture({(0, "msmf"): "black"}, [])
    with pytest.raises(cam.CameraOpenError) as ei:
        cam.open_camera(cfg(max_index=2), f)
    e = ei.value
    assert len(e.attempts) == 4                      # 2 個 index × 2 個 API（not_opened/black 不重試 fourcc）
    msg = str(e)
    assert "black_frames" in msg and "privacy" in msg and "camera_probe" in msg


def test_failed_attempts_release_capture(win32):
    caps = []

    def factory(i, api):
        c = _Cap("black")
        caps.append(c)
        return c

    with pytest.raises(cam.CameraOpenError):
        cam.open_camera(cfg(max_index=1), factory)
    assert caps and all(c.released for c in caps)


def test_short_description():
    a = cam.OpenAttempt(index=0, api="dshow", fourcc_requested="MJPG", reason="not_opened")
    assert "not_opened" in a.short()


@pytest.mark.camera
def test_real_camera_opens():
    """真機：$env:COACH_TEST_CAMERA=1; uv run python -m pytest -m camera"""
    from coach.core.config import load_config

    c = load_config().source.camera
    cap, chosen, attempts = cam.open_camera(c)
    try:
        assert chosen.ok, [a.short() for a in attempts]
    finally:
        cap.release()
