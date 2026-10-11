"""除錯 UI（T2.7）：疊圖函式在架機與計數兩種狀態下都不會丟例外（不需要視窗）。"""

import numpy as np

from coach.app.overlay import draw_session, render
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.core.config import load_config
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.plugins import load_all


def test_overlay_setup_and_counting_states():
    load_all()
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat",
                                                "source.synthetic.seconds=5"])
    src = FRAME_SOURCES.build(cfg.source, seed=0)
    pipe = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1))
    sess = SetSession(cfg)
    seen = set()
    for raw in src:
        st = pipe.step(raw)
        tick = sess.step(st)
        for mirror in (False, True):
            img = render(st, 30.0, 0, mirror, False, None)
            draw_session(img, sess, tick, mirror)
            assert img.shape == raw.bgr.shape and img.dtype == np.uint8
        seen.add(tick.state)
    assert seen == {"setup", "counting"}
