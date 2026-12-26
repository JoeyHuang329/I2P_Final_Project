"""處方迴圈單元測試（Day 1 實機回報 #1）：架機檢核通過時人還站著 → 不量、不計逾時。"""

from coach.catalog import load_catalog
from coach.core.config import load_config
from coach.engine.prescription import PrescriptionLoop


def _loop(vid="pu_std"):
    cfg = load_config(profile="synthetic")
    return PrescriptionLoop(load_catalog()[vid], cfg.engine.prescription, False,
                            lambda m: "full", "elbow_angle")


def test_not_in_position_waits_without_timeout_or_cues():
    p = _loop()
    p.start(0.0)
    cues = []
    for i in range(30 * 20):                       # 站著 20 秒（支撐線約 85°）
        r = p.step_setup(i / 30, {"support_incline_deg": 85.0}, 1.0, in_position=False)
        cues += r.cues
        assert not r.done and not r.events
    assert cues == [] and p.state == "SETUP_KNOBS"
    for i in range(30 * 3):                        # 趴好：支撐線約 0°
        r = p.step_setup(20 + i / 30, {"support_incline_deg": 0.5}, 1.0, in_position=True)
        if r.done:
            break
    assert r.done and p.ready["ok"] and not p.ready["timeout"]
    assert p.ready["t"] - 20 < 1.6                 # 就位後約 1 秒（hold）＋0.5 秒窗


def test_timeout_counts_from_first_in_position():
    p = _loop()
    p.start(0.0)
    t = 0.0
    while t < 5:                                   # 站著 5 秒
        p.step_setup(t, {"support_incline_deg": 85.0}, 1.0, in_position=False)
        t += 1 / 30
    r = None
    while t < 30:                                  # 就位但一直不對（手撐高）
        r = p.step_setup(t, {"support_incline_deg": 25.0}, 1.0, in_position=True)
        if r.done:
            break
        t += 1 / 30
    assert r.done and p.ready["timeout"]
    assert 14.9 <= p.ready["t"] <= 15.1           # 5 s 站立 + 10 s 逾時
