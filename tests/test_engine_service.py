"""EngineService（v1 程式碼包 B；02 §4.3、§8）：背景執行緒、事件、拔鏡頭重連、站立校準。"""

import queue
import time

import pytest

from coach.app.engine_service import EngineBusy, EngineService


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    return EngineService(profile="synthetic", cli=["web.synthetic_seconds=12"], realtime=False,
                         audio=False)


def _drain(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


def test_synthetic_set_produces_events_jpeg_and_summary(svc):
    q = svc.subscribe()
    svc.start("pu_std", source="synthetic")
    with pytest.raises(EngineBusy):
        svc.start("pu_std", source="synthetic")
    s = svc.wait(60)
    assert s["reps_valid"] >= 3 and s["prescription"]["ready"]["ok"]
    ev = _drain(q)
    types = {e["type"] for e in ev}
    assert {"status", "tick", "rep", "cue", "prescription_ready", "knob_check", "done"} <= types
    assert any(e["type"] == "cue" and e["text"] for e in ev)          # 提示文字已翻譯
    seq, jpg = svc.latest_jpeg()
    assert seq > 0 and jpg[:2] == b"\xff\xd8"
    assert svc.status()["state"] == "done" and not svc.running


def test_stop_mid_set_keeps_summary(svc):
    svc.start("sq_std", source="synthetic")
    time.sleep(0.5)
    s = svc.stop(wait=True)
    assert s is not None and s["variation"] == "sq_std"


def test_camera_unplug_reconnects_and_keeps_counting(tmp_path, monkeypatch):
    """R2：執行中拔鏡頭 → 顯示重試；插回後恢復，同一組繼續計數（不當機、不重來）。"""
    from coach.catalog import load_catalog, synthetic_overrides
    from coach.source.synthetic import SyntheticSource

    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    opened = []

    def factory(cfg, attempt):
        opened.append(attempt)
        if attempt == 1:
            raise RuntimeError("still unplugged")             # 第一次重試失敗
        secs = 9.0 if attempt == 0 else 6.0
        syn = cfg.source.model_copy(update={"synthetic": cfg.source.synthetic.model_copy(
            update={"seconds": secs})})
        ov = synthetic_overrides(load_catalog()["pu_std"], syn.synthetic)
        return SyntheticSource(syn, realtime=False, exercise="pushup", variation=ov)

    svc = EngineService(profile="synthetic", source_factory=factory, realtime=False, audio=False,
                        cli=["web.camera_retry_s=0.05", "recording.enabled=false"])
    q = svc.subscribe()
    svc.start("pu_std", source="camera", extra_cli=["source.kind=camera"])
    deadline = time.time() + 60
    seen = []
    while time.time() < deadline:
        seen += _drain(q)
        if opened.count(2) and any(e["type"] == "camera" and e["status"] == "ok" for e in seen):
            break
        time.sleep(0.05)
    time.sleep(0.5)
    s = svc.stop(wait=True)
    seen += _drain(q)
    cams = [e["status"] for e in seen if e["type"] == "camera"]
    assert cams[:2] == ["retrying", "ok"] and opened[:3] == [0, 1, 2]
    assert s["reps_attempted"] >= 2                           # 斷線前後的次數都在同一組


def test_standing_calibration_mode_saves_file(svc):
    svc.start(None, source="synthetic", mode="calibrate",
              extra_cli=["source.synthetic.motion=idle", "source.synthetic.yaw_deg=0"])
    s = svc.wait(60)
    assert s["calibration"]["status"] == "ok", s
    assert svc.calib_path.exists()


def test_frame_stream_closes_reconnected_camera_on_early_exit(svc):
    from types import SimpleNamespace
    from unittest.mock import MagicMock, Mock

    first = MagicMock()
    first.__iter__ = Mock(return_value=iter([1]))
    second = MagicMock()
    second.__iter__ = Mock(return_value=iter([2, 3]))
    cfg = SimpleNamespace(source=SimpleNamespace(kind="camera"),
                          web=SimpleNamespace(camera_retry_s=0))
    svc._open_source = Mock(return_value=second)
    stream = svc._frames(cfg, first)
    assert next(stream) == 1
    assert next(stream) == 2
    stream.close()
    first.close.assert_called_once()
    second.close.assert_called_once()


def test_frame_stream_stop_during_reconnect_is_prompt(svc):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    first = MagicMock()
    first.__iter__.return_value = iter([])
    cfg = SimpleNamespace(source=SimpleNamespace(kind="camera"),
                          web=SimpleNamespace(camera_retry_s=100))
    assert list(svc._frames(cfg, first, deadline=time.monotonic() + 0.02)) == []
    first.close.assert_called_once()
