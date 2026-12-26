"""《技術方法論》裡標示〔實驗〕的數字。不需要鏡頭、手機、模型與網路。

    uv run python docs/report/experiments.py            # 全部
    uv run python docs/report/experiments.py view       # 只跑一項：clock | hysteresis | view | plans
"""

from __future__ import annotations

import math
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from coach.core.config import load_config  # noqa: E402


def clock(networks: int = 40) -> None:
    """2.3：以擷取時間或到達時間計數，經過同樣的隨機網路。"""
    import test_remote_source as t
    good, seen = Counter(), Counter()
    for seed in range(networks):
        arrivals, last = t.network(825, seed), [0.0]

        def by_arrival(lm, now, last=last):
            last[0] = max(now, last[0] + 1e-3)
            return replace(lm, t=last[0])

        a = t.via_protocol(t.SQUAT, arrivals=arrivals, digits=5)
        b = t.via_protocol(t.SQUAT, arrivals=arrivals, retime=by_arrival, gap_s=99.0)
        good["capture"] += (a["reps_valid"], a["reps_attempted"]) == (7, 10)
        good["arrival"] += (b["reps_valid"], b["reps_attempted"]) == (7, 10)
        seen[b["reps_valid"], b["reps_attempted"]] += 1
    print(f"correct with capture time: {good['capture']}/{networks}; with arrival time: {good['arrival']}/{networks}")
    print("arrival time gave (valid, attempted):", dict(seen.most_common()))
    size = [len(t.to_json(p, digits=5)) for p in t.load_session(t.SQUAT).pose_frames()]
    print(f"one message: {np.mean(size):.0f} bytes on average, {np.mean(size) * 30 / 1000:.0f} kB/s at 30 fps")


def hysteresis() -> None:
    """3.3：遲滯的作用。雜訊標準差 2 度。"""
    from coach.engine.fsm import RepFSM
    rng, base = np.random.default_rng(0), load_config().engine.fsm["squat"]
    rep = np.concatenate([np.full(20, 175.0), np.linspace(175, 94, 25), np.full(30, 94.0), np.linspace(94, 175, 25), np.full(10, 175.0)])
    for name, change in (("10 deg", {}), ("none", {"bottom_exit": 95.001})):
        fsm, phases, n = RepFSM(base.model_copy(update=change)), 0, 0
        for _ in range(200):
            for s in rep:
                n += 1
                phases += sum(e.kind == "phase" for e in fsm.update(float(s + rng.normal(0, 2)), n / 30))
        print(f"bottom hysteresis {name}: {fsm.reps_valid} valid of 200, {phases / 200:.1f} phase changes per rep")
    for name, change in (("10 deg and 0.12 s", {}), ("none", {"descend_enter": 164.99, "min_dwell_s": 0.0})):
        fsm = RepFSM(base.model_copy(update=change))
        for n in range(30 * 600):
            fsm.update(float((175 if n < 30 else 163) + rng.normal(0, 2)), n / 30)
        print(f"standing still for 10 minutes, top hysteresis {name}: {fsm.reps_attempted} false attempts")


def view() -> None:
    """7.1：方向造成的膝角誤差，以及投影公式的預測。"""
    from coach.app.live import build
    from coach.app.pipeline import Tier1Pipeline
    for yaw in (90, 80, 70, 65, 60, 50, 45, 30):
        cfg = load_config(profile="synthetic", cli=["session.exercise=squat", "session.view=lateral", "recording.enabled=false", f"source.synthetic.yaw_deg={yaw}",
                                                    "source.synthetic.noise_px=0", "source.synthetic.squat_depths=[0.85]", "source.synthetic.seconds=5"])
        source, backend, _ = build(cfg, realtime_synthetic=False)
        pipe = Tier1Pipeline(cfg, backend)
        states = [pipe.step(raw) for raw in source]
        flat, solid = (min(v for s in states if (v := s.feature(name)) is not None) for name in ("knee_angle", "knee_angle_3d"))
        formula = 2 * math.degrees(math.atan(math.tan(math.radians(92 / 2)) / math.sin(math.radians(yaw))))
        print(f"phi {yaw:2d} deg: 2D {flat:5.1f}   formula {formula:5.1f}   3D {solid:5.1f}")


def plans() -> None:
    """6.2：規則允許的計畫有幾種。"""
    from coach.kb import load_catalog_with_knowledge
    from coach.web.workout_plan import PlanRequest, _layout, plannable
    cards = plannable(load_catalog_with_knowledge(), load_config().web.plan_exclude)
    for level in ("beginner", "regular"):
        for tools in (False, True):
            days = _layout(PlanRequest(level=level, days=3, minutes=20, mat=tools, chair=tools), cards)
            print(f"{level}, mat and chair {'yes' if tools else 'no '}: {math.prod(len(slot) for day in days for slot in day)} possible plans")


if __name__ == "__main__":
    known = {"clock": clock, "hysteresis": hysteresis, "view": view, "plans": plans}
    for key in sys.argv[1:] or known:
        print(f"== {key}")
        known[key]()
