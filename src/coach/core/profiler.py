"""延遲打點（附錄B §9）。用法：

    with PROF["infer"]:
        pose = backend.infer(raw)

按 p 印出 report()。所有時間單位為毫秒。
"""

from __future__ import annotations

import collections
import time

import numpy as np

STAGES = ("capture", "infer", "filter", "geometry", "features", "fsm", "detect", "setup", "record",
          "audio",
          "overlay", "ui", "frame")


class Stage:
    def __init__(self, name: str, n: int = 600):
        self.name = name
        self.buf: collections.deque[float] = collections.deque(maxlen=n)
        self._t = 0.0

    def __enter__(self) -> Stage:
        self._t = time.perf_counter()
        return self

    def __exit__(self, *exc: object) -> None:
        self.buf.append((time.perf_counter() - self._t) * 1000.0)

    def add(self, ms: float) -> None:
        self.buf.append(ms)

    def summary(self) -> dict[str, float]:
        if not self.buf:
            return {}
        a = np.asarray(self.buf)
        return {"mean": float(a.mean()), "p50": float(np.percentile(a, 50)),
                "p95": float(np.percentile(a, 95)), "max": float(a.max()), "n": len(a)}

    def stats(self) -> str:
        s = self.summary()
        if not s:
            return f"{self.name:>9}: -"
        return (f"{self.name:>9}: mean {s['mean']:6.2f} | p50 {s['p50']:6.2f} | "
                f"p95 {s['p95']:6.2f} | max {s['max']:6.2f} ms  (n={s['n']})")


class Profiler(dict):
    def __missing__(self, key: str) -> Stage:
        st = Stage(key)
        self[key] = st
        return st

    def report(self) -> str:
        return "\n".join(s.stats() for s in self.values())

    def reset(self) -> None:
        for s in self.values():
            s.buf.clear()

    def as_dict(self) -> dict[str, dict[str, float]]:
        return {k: s.summary() for k, s in self.items() if s.buf}


PROF = Profiler()
for _s in STAGES:
    PROF[_s]


def report() -> str:
    return PROF.report()


class FpsMeter:
    """以實際送達時間戳計算 FPS（不是相機宣稱的 fps）。"""

    def __init__(self, window: int = 60):
        self.ts: collections.deque[float] = collections.deque(maxlen=window)

    def tick(self, t: float | None = None) -> float:
        self.ts.append(time.perf_counter() if t is None else t)
        if len(self.ts) < 2:
            return 0.0
        span = self.ts[-1] - self.ts[0]
        return (len(self.ts) - 1) / span if span > 0 else 0.0
