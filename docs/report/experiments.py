"""技術報告 04–06 裡標示〔實驗〕的數字。不需要鏡頭、手機、模型與網路。

    uv run python docs/report/experiments.py            # 全部（約 10 分鐘）
    uv run python docs/report/experiments.py view size  # 只跑這幾項

    04：clock | hysteresis | view | plans      05：filters | size | direction | noise | border      06：faults | remedy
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


# ─────────────── 05 感知與量測 ───────────────
def _synthetic(*cli):
    """合成深蹲的每一幀：(RawFrame, FrameState)。"""
    from coach.app.live import build
    from coach.app.pipeline import Tier1Pipeline
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat", "session.view=lateral", "recording.enabled=false", *cli])
    source, backend, _ = build(cfg, realtime_synthetic=False)
    pipe = Tier1Pipeline(cfg, backend)
    return [(raw, pipe.step(raw)) for raw in source]


def _knee(pose) -> float:
    from coach.geometry.angles import angle_at
    from coach.perception.skeletons import MEDIAPIPE33 as J
    p = pose.kp2d_px()
    return float(np.mean([angle_at(p[J.hip_left], p[J.knee_left], p[J.ankle_left]), angle_at(p[J.hip_right], p[J.knee_right], p[J.ankle_right])]))


def filters() -> None:
    """05 §3：同一段雜訊，不同濾波器的抖動與延遲。"""
    from types import SimpleNamespace

    from coach.filtering.one_euro import OneEuro
    from coach.geometry.scale import torso_length
    from coach.perception.skeletons import MEDIAPIPE33 as J
    fc = load_config().filtering
    clean = [r.truth["pose"] for r, _ in _synthetic("source.synthetic.noise_px=0", "source.synthetic.seconds=12", "source.synthetic.stand_s=3")]
    noisy = [r.truth["pose"] for r, _ in _synthetic("source.synthetic.noise_px=3", "source.synthetic.seconds=12", "source.synthetic.stand_s=3")]
    t, truth = np.array([p.ts for p in clean]), np.array([_knee(p) for p in clean])
    fixed = lambda hz: SimpleNamespace(mincutoff=hz, beta=0.0, dcutoff=1.0)      # noqa: E731
    fine = np.arange(-0.05, 0.4, 0.002)
    for name, c in (("no filter", None), ("fixed 1 Hz", fixed(1.0)), ("fixed 4 Hz", fixed(4.0)),
                    ("One Euro, counting", fc.one_euro), ("One Euro, warnings", fc.l0_branch)):
        out = []
        f = OneEuro(c.mincutoff, c.beta, c.dcutoff) if c else None
        for p in noisy:
            k = torso_length(p.kp2d_px(), J)
            out.append(_knee(p if f is None else p.replace(kp2d=f(p.kp2d_px() / k, p.ts) * k / np.array(p.image_wh))))
        out = np.array(out)
        still, moving = (t > 1.0) & (t < 2.9), t > 3.5
        lag = fine[int(np.argmin([np.mean((out[moving] - np.interp(t[moving] - d, t, truth)) ** 2) for d in fine]))]
        print(f"{name:20s} jitter {np.std(out[still]):4.2f} deg   delay {1000 * lag:4.0f} ms   depth error {np.min(out[moving]) - np.min(truth):+5.1f} deg")


def size() -> None:
    """05 §4：人在畫面裡越小，角度越抖；和誤差公式比較。"""
    from coach.perception.skeletons import MEDIAPIPE33 as J
    for distance in (2.5, 3.0, 4.0, 6.0, 8.0):
        rows = _synthetic(f"source.synthetic.distance_m={distance}", "source.synthetic.noise_px=1.5", "source.synthetic.motion=idle", "source.synthetic.seconds=20")
        raw, angle = [r.truth["pose"] for r, _ in rows], []
        from coach.geometry.angles import angle_at
        for p in raw:
            q = p.kp2d_px()
            angle.append(angle_at(q[J.hip_left], q[J.knee_left], q[J.ankle_left]))
        q = np.median([p.kp2d_px() for p in raw], axis=0)
        a, b = np.linalg.norm(q[J.hip_left] - q[J.knee_left]), np.linalg.norm(q[J.ankle_left] - q[J.knee_left])
        bent = np.median(angle)
        print(f"{distance:.1f} m: thigh {a:3.0f} px, shank {b:3.0f} px, median angle {bent:5.1f}, spread {np.std(angle):4.2f} deg, bound {math.degrees(math.sqrt(2) * 1.5 * (1 / a + 1 / b)):4.2f} deg")


def direction() -> None:
    """05 §5：身體方向估計的誤差。"""
    for yaw in (0, 15, 30, 45, 60, 75, 90):
        got = [s.view for _, s in _synthetic(f"source.synthetic.yaw_deg={yaw}", "source.synthetic.motion=idle", "source.synthetic.noise_px=3", "source.synthetic.seconds=6")][30:]
        a, b, f = (np.array([abs(getattr(v, k)) for v in got]) for k in ("phi_a", "phi_b", "phi"))
        print(f"true {yaw:2d}: method A {np.median(a):5.1f}   method B {np.median(b):5.1f}   combined {np.median(f):5.1f} (95% within {np.percentile(np.abs(f - yaw), 95):4.1f} deg)   confidence {np.median([v.conf for v in got]):.2f}")


# ─────────────── 計數的耐受度 ───────────────
def _count(frames, cfg) -> tuple[int, int, dict]:
    from coach.app.pipeline import Tier1Pipeline
    from coach.app.session import SetSession
    from coach.source.replay import ReplayBackend
    pipe, session = Tier1Pipeline(cfg, ReplayBackend()), SetSession(cfg)
    for raw in frames:
        session.step(pipe.step(raw), None)
    s = session.summary()
    return s.reps_valid, s.reps_attempted, s.invalid_reasons


DEPTHS = [1.0, 1.0, 0.45, 1.0, 1.0, 0.45, 1.0, 1.0, 0.45, 1.0]


def _ten(noise: float, seed: int, *cli):
    """10 下深蹲，第 3、6、9 下故意半程：正確答案 7 下有效。"""
    from coach.source.synthetic import SyntheticSource
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat", "session.view=lateral", "recording.enabled=false", "source.synthetic.seconds=27.5",
                                                "source.synthetic.squat_depths=[" + ",".join(map(str, DEPTHS)) + "]", f"source.synthetic.noise_px={noise}", *cli])
    return cfg, list(SyntheticSource(cfg.source, seed=seed, exercise="squat"))


def noise(seeds: int = 10) -> None:
    """05 §7：關節點雜訊多大時會數錯。"""
    for px in (0, 1.5, 3, 5, 8, 12, 16):
        got = Counter()
        for seed in range(seeds):
            cfg, frames = _ten(px, seed)
            got[_count(frames, cfg)[:2]] += 1
        print(f"noise {px:4.1f} px: correct {got[7, 10]}/{seeds}   {dict(got.most_common(3))}")


def border(seeds: int = 6) -> None:
    """05 §7：最低膝角在 95 度附近時，被算成有效的比例。每格 10 下 × seeds。"""
    from coach.source.synthetic import SyntheticSource
    for px in (1.5, 3.0):
        line = []
        for true in (91, 93, 94, 95, 96, 97, 98, 99, 100, 102):
            valid = 0
            for seed in range(seeds):
                cfg = load_config(profile="synthetic", cli=["session.exercise=squat", "session.view=lateral", "recording.enabled=false", "source.synthetic.seconds=27.5",
                                                            f"source.synthetic.squat_depths=[{(180 - true) / 105:.5f}]", f"source.synthetic.noise_px={px}"])
                valid += _count(list(SyntheticSource(cfg.source, seed=seed, exercise="squat")), cfg)[0]
            line.append(f"{true}: {valid / (10 * seeds):4.0%}")
        print(f"noise {px} px   " + "  ".join(line))


def faults(seeds: int = 10) -> None:
    """06 §3：故意弄壞輸入，看計數怎麼反應。over = 多算有效的次數（最嚴重的錯誤）。

    除非另外註明，故障從第 1.4 秒開始：架機檢查已通過，第一下還沒開始。
    """
    from coach.perception.skeletons import MEDIAPIPE33 as J
    from coach.perception.types import PoseFrame

    def lose(raw):
        p = raw.truth["pose"]
        return replace(raw, truth={"pose": PoseFrame.empty(p.ts, 33, p.skeleton, p.image_wh, p.frame_idx, p.backend)})

    def hide(raw, joints, vis=0.1, shift=0.0, rng=None):
        p = raw.truth["pose"]
        v, k = p.vis.copy(), p.kp2d.copy()
        v[joints] = vis
        if shift:
            k[joints] += rng.normal(0, shift, (len(joints), 2))
        return replace(raw, truth={"pose": p.replace(vis=v, kp2d=k)})

    knees = [J.knee_left, J.knee_right]
    after = 1.4

    def cases(frames, rng):
        yield "no fault", frames
        for keep in (15, 10, 6, 4):
            yield f"{keep} fps", [f for i, f in enumerate(frames) if f.ts < after or int(i * keep / 30) != int((i - 1) * keep / 30)]
        for share in (0.2, 0.5, 0.8):
            yield f"{share:.0%} of frames lost at random", [f for f in frames if f.ts < after or rng.random() >= share]
        for gap in (0.3, 1.0):
            starts = [3.0 + 5 * n for n in range(5)]
            yield f"nobody detected for {gap} s, 5 times", [lose(f) if any(s <= f.ts < s + gap for s in starts) else f for f in frames]
        for share in (0.2, 0.5):
            yield f"both knees hidden in {share:.0%} of frames", [hide(f, knees) if f.ts > after and rng.random() < share else f for f in frames]
        yield "both knees hidden all the time", [hide(f, knees) if f.ts > after else f for f in frames]
        yield "both knees hidden in 20% of frames, from the very start", [hide(f, knees) if rng.random() < 0.2 else f for f in frames]
        yield "knees jump 10% of the picture in 5% of frames, still 'visible'", [hide(f, knees, 0.9, 0.1, rng) if f.ts > after and rng.random() < 0.05 else f for f in frames]

    total: dict[str, Counter] = {}
    for seed in range(seeds):
        cfg, frames = _ten(1.5, seed)
        for name, changed in cases(frames, np.random.default_rng(seed)):
            valid, tried, _ = _count(changed, cfg)
            total.setdefault(name, Counter()).update({"exact": (valid, tried) == (7, 10), "over": max(0, valid - 7), "under": max(0, 7 - valid)})
    for name, c in total.items():
        print(f"{name:62s} exact {c['exact']}/{seeds}   missed {c['under'] / seeds:4.1f} of 7   over-counted {c['over']}")


def remedy(seeds: int = 10) -> None:
    """06 §3：跳動的關節造成多算；到底也要求停留一小段時間的話會怎樣（沒有改進產品，只在這裡試）。"""
    from coach.app import session
    from coach.engine.fsm import Phase, RepFSM
    from coach.perception.skeletons import MEDIAPIPE33 as J

    def with_dwell(seconds: float):
        class Slow(RepFSM):
            since = None

            def update(self, s, t, violations=frozenset(), why=None):
                if s is not None and self.phase is Phase.DESCEND and s <= self.cfg.bottom_enter:
                    self.since = t if self.since is None else self.since
                    if t - self.since < seconds:
                        s = self.cfg.bottom_enter + 0.01             # 還沒停夠久：當作還差一點點
                else:
                    self.since = None
                return super().update(s, t, violations, why)
        return Slow

    normal = session.RepFSM
    for wait in (0.0, 0.05, 0.10):
        session.RepFSM = normal if wait == 0 else with_dwell(wait)
        exact = over = clean = 0
        for seed in range(seeds):
            cfg, frames = _ten(1.5, seed)
            clean += _count(frames, cfg)[:2] == (7, 10)
            rng = np.random.default_rng(seed)
            for i, f in enumerate(frames):
                if f.ts > 1.4 and rng.random() < 0.05:
                    p = f.truth["pose"]
                    v, k = p.vis.copy(), p.kp2d.copy()
                    v[[J.knee_left, J.knee_right]] = 0.9
                    k[[J.knee_left, J.knee_right]] += rng.normal(0, 0.1, (2, 2))
                    frames[i] = replace(f, truth={"pose": p.replace(vis=v, kp2d=k)})
            valid, tried, _ = _count(frames, cfg)
            exact, over = exact + ((valid, tried) == (7, 10)), over + max(0, valid - 7)
        print(f"stay at the bottom for {wait:.2f} s: clean input exact {clean}/{seeds}; jumping knees exact {exact}/{seeds}, over-counted {over}")
    session.RepFSM = normal


if __name__ == "__main__":
    known = {"clock": clock, "hysteresis": hysteresis, "view": view, "plans": plans,
             "filters": filters, "size": size, "direction": direction, "noise": noise, "border": border, "faults": faults, "remedy": remedy}
    for key in sys.argv[1:] or known:
        print(f"== {key}")
        known[key]()
