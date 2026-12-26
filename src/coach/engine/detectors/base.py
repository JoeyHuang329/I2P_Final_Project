"""偵測器的共同骨架（W3 的最小版本）。

計畫書的五道閘（W4 T4.1 會抽成 Guarded 裝飾器；先有一個具體例子，抽象才不會抽錯）：
    1 相位門控   ：呼叫端給 phase_ok（例：棒式只在 HOLD / BROKEN 判定）
    2 視角門控   ：查凍結視角的 can_diagnose()：off → 不判定；degraded → 閾值 × degraded_relax
    3 時間確認   ：超標要「持續」confirm_ms 毫秒（用時間窗，不用幀數——幀率會變）
    4 冷卻       ：同一偵測器 cooldown_s 秒內不重複發出
    5 關鍵點信心 ：kp_conf < min_kp_conf → 不判定（寧可漏掉，也不要在使用者做對時大吼）

純邏輯、不做 I/O：輸入時間與量測值，輸出 Detection 或 None。播音由 app 層負責。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Detection:
    code: str
    level: str                      # L0 / L1 / L2
    value: float                    # 確認當下的量測值
    threshold: float                # 實際使用的閾值（已含 degraded 放寬）
    severity: float                 # 超標程度（value / threshold − 1，≥ 0）
    confidence: float               # 0–1；UI 的「信心：高/中/低」（W4 T4.9）
    view_mode: str                  # full | degraded
    t_onset: float                  # 第一次超標的幀時間（來源時間戳）
    t_confirm: float                # 確認的幀時間
    t_decided: float                # 做出決定的 perf_counter（延遲拆解用，T3.6）
    cue: str | None = None
    tier: int = 1

    def as_dict(self) -> dict:
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in asdict(self).items()}


# measure(value, thresholds, relax) -> (over: bool, threshold_used: float)
Measure = Callable[[float, dict[str, float], float], tuple[bool, float]]


class TimedDetector:
    def __init__(self, code: str, cfg, signal: str, measure: Measure, clock=time.perf_counter):
        self.code = code
        self.cfg = cfg
        self.signal = signal
        self.measure = measure
        self.clock = clock
        self.reset()

    def reset(self) -> None:
        self._onset: float | None = None
        self._last_fire: float | None = None
        self.n_fired = 0
        self.n_suppressed = {"view_off": 0, "kp_conf": 0, "phase": 0, "cooldown": 0}

    def prepare(self, value: float | None, phase: str) -> float | None:
        """v1：把原始特徵轉成偵測器要比較的量（預設不轉）。需要「同組基準」的偵測器覆寫它
        （SQ_VALGUS：kasr_3d → 相對站姿基準的下降比例）。每一幀都會被呼叫，包含 phase 不對的幀。"""
        return value

    def step(self, value: float | None, t: float, *, phase_ok: bool, view_mode: str,
             kp_conf: float, thresholds: dict[str, float] | None = None) -> Detection | None:
        c = self.cfg
        if not phase_ok:
            self._onset = None
            self.n_suppressed["phase"] += 1
            return None
        if view_mode == "off":
            self._onset = None
            self.n_suppressed["view_off"] += 1
            return None
        if value is None or kp_conf < c.min_kp_conf:
            self._onset = None
            if value is not None:
                self.n_suppressed["kp_conf"] += 1
            return None
        relax = c.degraded_relax if view_mode == "degraded" else 1.0
        over, thr = self.measure(value, thresholds or c.thresholds, relax)
        if not over:
            self._onset = None
            return None
        if self._onset is None:
            self._onset = t
        if (t - self._onset) * 1000.0 < c.confirm_ms:
            return None
        if self._last_fire is not None and t - self._last_fire < c.cooldown_s:
            self.n_suppressed["cooldown"] += 1
            return None
        self._last_fire = t
        self.n_fired += 1
        sev = max(abs(value) / abs(thr) - 1.0, 0.0) if thr else 0.0
        conf = (0.85 if view_mode == "full" else 0.55) * min(1.0, kp_conf / 0.8)
        det = Detection(code=self.code, level=c.level, value=float(value), threshold=float(thr),
                        severity=float(sev), confidence=float(conf), view_mode=view_mode,
                        t_onset=float(self._onset), t_confirm=float(t), t_decided=self.clock(),
                        cue=c.cue)
        self._onset = None
        return det
