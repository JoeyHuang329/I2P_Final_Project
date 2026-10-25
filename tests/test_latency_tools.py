"""T3.6 工具：高速攝影幀號換算、內部延遲拆解。"""

import importlib.util

import pytest

from coach.core.paths import REPO_ROOT


def _load(name):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "tools" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_hs_frames_to_ms():
    hs = _load("latency_hs")
    res = hs.compute([{"trial": "1", "f_onset": "100", "f_flash": "121", "f_audio": "136", "fps": "240"},
                      {"trial": "2", "f_onset": "10", "f_flash": "", "f_audio": "58", "fps": ""}])
    t = res["trials"]
    assert t[0]["onset_to_audio_ms"] == pytest.approx(150.0)
    assert t[0]["flash_to_audio_ms"] == pytest.approx(62.5)
    assert t[1]["onset_to_flash_ms"] is None and t[1]["onset_to_audio_ms"] == pytest.approx(200.0)
    assert res["pass"] is True                         # P95 of [150, 200] = 197.5


def test_internal_report_pairs_detection_and_cue(tmp_path):
    lr = _load("latency_report")
    det = {"kind": "detection", "t": 5.1, "info": {"code": "PL_SAG", "level": "L0", "value": 12.0,
           "threshold": 8.0, "view_mode": "full", "t_onset": 100.000, "t_confirm": 100.100,
           "t_decided": 100.130}}
    cue = {"kind": "cue", "code": "PL_SAG", "cue_id": "cue_pl_sag", "t_frame": 100.100,
           "t_decided": 100.130, "t_request": 100.131, "t_first_write": 100.140,
           "dac_delay_s": 0.020, "outcome": "played"}
    rows = lr.pair_events([det, cue])
    r = rows[0]
    assert r["onset_to_confirm_ms"] == pytest.approx(100)
    assert r["confirm_to_decided_ms"] == pytest.approx(30)
    assert r["request_to_write_ms"] == pytest.approx(9)
    assert r["internal_total_ms"] == pytest.approx(100 + 30 + 1 + 9 + 20)
