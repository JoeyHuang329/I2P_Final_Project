"""處方迴圈（v1 程式碼包 A；03 §3、02 §5；裁決 D8）。

    PRESCRIBE   播 intro_cue（認知軌）
    SETUP_KNOBS 起始姿勢量靜態旋鈕（contact、incline、width）
                  ├ 全部達標（或此視角無法判斷）且連續 setup_hold_s → cue_prescription_ok → 完成
                  ├ 不達標 → 每 setup_cue_every_s 說一次「最需要修的那一個」的 cue_low／cue_high
                  └ setup_timeout_s 逾時 → 照樣完成（timeout=True；D8 不懲罰）
    COUNTING    每一下結束（on_rep）：量 rom（rep:rom_min）、tempo（rep:ecc_s，只有「慢慢下」開啟時）、
                width 漂移（這一下開始前在頂端量的值）→ knob_check 事件
                同一旋鈕連續 mismatch_reps 下不符 → variation_mismatch → 提示（同旋鈕冷卻）

純邏輯、不做 I/O：輸入時間、特徵值、RepResult 與「這個 metric 在目前視角能不能判斷」，
輸出事件（dict）與提示請求 (cue_id, level)。計數由 RepFSM 負責，這裡**不改變計數**（D8）；
K3 不達標的那一下，RepFSM 本來就會記 HALF_REP。

規則（03 §3.2）：
* 一次只修一件事：多個旋鈕同時不符時，依 contact → incline → width → rom → tempo 只說第一個
* 信心不足不判斷：metric 為 None、視角合約 off、或關鍵點信心不足 → 不記 knob_check，
  記成 undetermined；結算頁顯示「這個旋鈕這組無法判斷」
* 起始姿勢的「暫時量不到」（架機檢核沒過、使用者提前轉身）≠「這個視角量不到」：
  前者不放行（等到量得到或逾時），後者放行並記 undetermined
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from coach.catalog import KNOB_ORDER, KnobTarget, VariationSpec

SETUP_WINDOW_S = 0.5          # 靜態旋鈕的「代表值」= 最近 0.5 秒的中位數


@dataclass
class _KnobStat:
    ok: int = 0
    n: int = 0
    undetermined: int = 0
    streak: int = 0           # 連續不符的下數
    last_cue_t: float = -1e9
    values: list[float] = field(default_factory=list)

    def as_dict(self) -> dict:
        d = {"ok": self.ok, "n": self.n, "undetermined": self.undetermined,
             "compliance": None if self.n == 0 else round(self.ok / self.n, 3)}
        if self.values:
            d["median"] = round(float(np.median(self.values)), 3)
        return d


@dataclass
class PrescriptionResult:
    events: list[dict] = field(default_factory=list)
    cues: list[tuple[str, str]] = field(default_factory=list)   # (cue_id, level)
    done: bool = False


def _judge(k: KnobTarget, v: float) -> tuple[bool, str | None]:
    lo, hi = k.expect
    if v < lo:
        return False, k.cue_low
    if v > hi:
        return False, k.cue_high
    return True, None


class PrescriptionLoop:
    """mode_of(metric) → "full" | "degraded" | "off"（由 session 以凍結視角查合約）。"""

    def __init__(self, spec: VariationSpec, pcfg, slow_eccentric: bool,
                 mode_of: Callable[[str], str], fsm_signal: str):
        self.spec = spec
        self.cfg = pcfg
        self.slow = slow_eccentric
        self.mode_of = mode_of
        self.fsm_signal = fsm_signal
        self.setup_knobs = spec.setup_knobs()
        self.rep_knobs = spec.rep_knobs(slow_eccentric)
        if slow_eccentric:   # K4 開啟時用 config 的目標（卡片上的 expect 只是預設）
            self.rep_knobs = [k.model_copy(update={"expect": tuple(pcfg.slow_ecc_s)})
                              if k.knob == "tempo" else k for k in self.rep_knobs]
        self.stats: dict[str, _KnobStat] = {k.knob: _KnobStat() for k in spec.knobs
                                            if k.knob != "tempo" or slow_eccentric}
        self.state = "IDLE"
        self.t_start: float | None = None
        self._since_ok: float | None = None
        self._last_setup_cue = -1e9
        self._buf: dict[str, deque[tuple[float, float]]] = {k.metric: deque()
                                                             for k in self.setup_knobs}
        self.ready: dict | None = None
        self._last_mismatch_t = -1e9
        self._t_in_pos: float | None = None     # 第一次就位的時間（提醒與逾時從這裡算）

    # ─────────────── 開始 ───────────────
    def start(self, t: float) -> PrescriptionResult:
        self.state = "SETUP_KNOBS" if self.setup_knobs else "COUNTING"
        self.t_start = t
        r = PrescriptionResult()
        r.events.append({"kind": "prescription_start", "t": t, "variation": self.spec.id,
                         "slow_eccentric": self.slow,
                         "knobs": [{"knob": k.knob, "metric": k.metric, "expect": list(k.expect),
                                    "phase": k.phase} for k in self.setup_knobs + self.rep_knobs]})
        r.cues.append((self.spec.intro_cue, "cognitive"))
        if self.state == "COUNTING":
            self.ready = {"ok": True, "timeout": False, "t": t, "no_setup_knobs": True}
            r.events.append({"kind": "prescription_ready", "t": t, **self.ready})
            r.done = True
        return r

    def _mode(self, metric: str) -> str:
        m = self.fsm_signal if metric.startswith("rep:") else metric
        try:
            return self.mode_of(m)
        except KeyError:
            return "off"

    # ─────────────── 起始姿勢 ───────────────
    def step_setup(self, t: float, feats: dict[str, float | None], kp_conf: float,
                   in_position: bool = True) -> PrescriptionResult:
        """in_position：使用者是否已經在這個動作的姿勢裡（RepFSM／HoldFSM 的 posture 閘門）。
        還沒就位時（例：伏地挺身卡架機檢核通過時人還站著）不量、不提醒、不計逾時——
        提醒間隔與 10 秒逾時都從「第一次就位」開始算（Day 1 實機回報 #1）。"""
        r = PrescriptionResult()
        if self.state != "SETUP_KNOBS":
            return r
        if not in_position:
            for buf in self._buf.values():
                buf.clear()
            self._since_ok = None
            return r
        if self._t_in_pos is None:
            self._t_in_pos = t
        judged: list[tuple[KnobTarget, bool, str | None]] = []
        for k in self.setup_knobs:
            v = feats.get(k.metric)
            buf = self._buf[k.metric]
            if v is not None and np.isfinite(v) and kp_conf >= self.cfg.min_kp_conf \
                    and self._mode(k.metric) != "off":
                buf.append((t, float(v)))
            while buf and t - buf[0][0] > SETUP_WINDOW_S:
                buf.popleft()
            if self._mode(k.metric) == "off":
                judged.append((k, True, None))      # 這個視角結構上量不到：不擋（結算記 undetermined）
                continue
            if not buf:
                judged.append((k, False, None))     # 暫時沒有可信的量測（例：使用者提前轉身）：等，不放行
                continue
            ok, cue = _judge(k, float(np.median([x for _, x in buf])))
            judged.append((k, ok, cue))
        all_ok = all(ok for _, ok, _ in judged)
        if all_ok:
            self._since_ok = t if self._since_ok is None else self._since_ok
            if t - self._since_ok >= self.cfg.setup_hold_s:
                return self._finish(t, timeout=False, r=r)
        else:
            self._since_ok = None
            elapsed = t - self._t_in_pos
            if elapsed >= self.cfg.setup_grace_s and t - self._last_setup_cue >= self.cfg.setup_cue_every_s:
                first = next((x for x in judged if not x[1]), None)
                if first is not None and first[2]:
                    r.cues.append((first[2], "L3"))
                    self._last_setup_cue = t
                    r.events.append({"kind": "prescription_cue", "t": t, "knob": first[0].knob,
                                     "cue": first[2]})
        if t - self._t_in_pos >= self.cfg.setup_timeout_s:
            return self._finish(t, timeout=True, r=r)
        return r

    def _finish(self, t: float, timeout: bool, r: PrescriptionResult) -> PrescriptionResult:
        all_ok = True
        for k in self.setup_knobs:
            st = self.stats[k.knob]
            buf = self._buf[k.metric]
            if not buf or self._mode(k.metric) == "off":
                st.undetermined += 1
                r.events.append({"kind": "knob_check", "t": t, "knob": k.knob, "metric": k.metric,
                                 "value": None, "expect": list(k.expect), "ok": None,
                                 "phase": "setup", "mode": self._mode(k.metric)})
                continue
            v = float(np.median([x for _, x in buf]))
            ok, _ = _judge(k, v)
            all_ok &= ok
            st.n += 1
            st.ok += int(ok)
            st.values.append(v)
            r.events.append({"kind": "knob_check", "t": t, "knob": k.knob, "metric": k.metric,
                             "value": round(v, 3), "expect": list(k.expect), "ok": ok,
                             "phase": "setup", "mode": self._mode(k.metric)})
        self.ready = {"ok": all_ok and not timeout, "timeout": timeout, "t": t}
        r.events.append({"kind": "prescription_ready", "t": t, **self.ready})
        r.cues.append(("cue_prescription_give_up", "cognitive") if timeout
                      else ("cue_prescription_ok", "L3"))
        self.state = "COUNTING"
        r.done = True
        return r

    def skip(self, t: float) -> list[str]:
        """管理員跳過：起始旋鈕一律記「未檢查」，不判斷也不提示；每一下的旋鈕照常量。回傳跳過了哪些旋鈕。"""
        for k in self.setup_knobs:
            self.stats[k.knob].undetermined += 1
        self.ready = {"ok": False, "timeout": False, "skipped": True, "t": t}
        self.state = "COUNTING"
        return [k.knob for k in self.setup_knobs]

    # ─────────────── 每一下 ───────────────
    def on_rep(self, t: float, rep, top_values: dict[str, float | None]) -> PrescriptionResult:
        """rep：RepResult；top_values：這一下開始前在頂端量到的靜態旋鈕值（width 漂移）。"""
        r = PrescriptionResult()
        if self.state != "COUNTING":
            return r
        mismatched: list[tuple[KnobTarget, str | None]] = []
        checks: list[tuple[KnobTarget, float | None]] = []
        for k in self.rep_knobs:
            v = rep.rom_min if k.metric == "rep:rom_min" else rep.ecc_s
            if k.knob == "tempo" and "HALF_REP" in rep.reasons:
                v = None                             # 半程時節奏沒有意義（與 RepFSM 一致）
            checks.append((k, v))
        for k in self.setup_knobs:
            if k.knob == "width":
                checks.append((k, top_values.get(k.metric)))
        for k, v in sorted(checks, key=lambda x: KNOB_ORDER.index(x[0].knob)):
            st = self.stats[k.knob]
            mode = "full" if k.knob == "tempo" else self._mode(k.metric)
            if v is None or not np.isfinite(v) or mode == "off":
                st.undetermined += 1
                continue
            ok, cue = _judge(k, float(v))
            st.n += 1
            st.ok += int(ok)
            st.values.append(float(v))
            st.streak = 0 if ok else st.streak + 1
            r.events.append({"kind": "knob_check", "t": t, "knob": k.knob, "metric": k.metric,
                             "value": round(float(v), 3), "expect": list(k.expect), "ok": ok,
                             "phase": "rep" if k.phase == "rep" else "top", "rep": rep.index,
                             "mode": mode})
            if st.streak >= self.cfg.mismatch_reps:
                mismatched.append((k, cue))
        if mismatched:
            k, cue = mismatched[0]                   # 一次只修一件事
            st = self.stats[k.knob]
            if t - st.last_cue_t >= self.cfg.mismatch_cooldown_s:
                st.last_cue_t = t
                st.streak = 0
                r.events.append({"kind": "variation_mismatch", "t": t, "knob": k.knob, "cue": cue,
                                 "rep": rep.index})
                if cue:
                    r.cues.append((cue, "L3"))
        return r

    def live_values(self) -> list[tuple[str, float | None, tuple[float, float], bool | None]]:
        """疊圖用：每個靜態旋鈕目前的代表值（最近 0.5 s 中位數）與是否在範圍內。"""
        out = []
        for k in self.setup_knobs:
            buf = self._buf[k.metric]
            if not buf or self._mode(k.metric) == "off":
                out.append((k.knob, None, k.expect, None))
                continue
            v = float(np.median([x for _, x in buf]))
            out.append((k.knob, v, k.expect, _judge(k, v)[0]))
        return out

    def summary(self) -> dict:
        knobs = {k: s.as_dict() for k, s in self.stats.items()}
        n = sum(s.n for s in self.stats.values())
        ok = sum(s.ok for s in self.stats.values())
        return {"variation": self.spec.id, "slow_eccentric": self.slow, "ready": self.ready,
                "knobs": knobs, "compliance": None if n == 0 else round(ok / n, 3)}
