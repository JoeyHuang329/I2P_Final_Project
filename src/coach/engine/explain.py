"""「為什麼這下不算」的結構化紀錄（v4 X1；docs/v4/E04 §1）。

只把既有的判定說出來，不新增判定，也不另存門檻：
* 次數／節奏：門檻取自這一組實際使用的 FsmCfg。
* 訊號中斷：原因、量到的值與門檻由特徵層當場回報（features/core.py 的 Missing）。
* 偵測器：值與門檻取自 Detection。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field

from coach.engine.detectors import Detection
from coach.features.core import LOST_TRACKING, POSTURE_CODES, Missing

# 這些原因代表「這一下沒有量完」，不是動作做得好不好的證據（workout_plan 用）
UNMEASURED_CODES = frozenset({LOST_TRACKING, *POSTURE_CODES})

# 每個動作必須看得到的關節（訊號 + 姿勢閘門）。提示只提這些，不叫使用者注意用不到的部位。
# tests/test_explain.py 會跟特徵的 needs 對照。
NEEDED_JOINTS = {
    "squat": ("hip", "knee", "ankle"),
    "pushup": ("shoulder", "elbow", "wrist", "hip"),
    "plank": ("shoulder", "hip", "ankle"),
    "leg_raise": ("shoulder", "hip", "knee", "ankle"),
    "jack": ("shoulder", "wrist", "hip", "ankle"),
    "burpee": ("shoulder", "elbow", "wrist", "hip", "knee", "ankle"),
}

DETECTOR_JOINT = {"PU_SAG": ("trunk", "deg"), "PL_SAG": ("trunk", "deg"), "SQ_VALGUS": ("knees", "ratio")}
BURPEE_MISSING = {"BURPEE_CROUCH": "plank", "BURPEE_PLANK": "pushup", "BURPEE_STAND": "jump"}


@dataclass(frozen=True)
class Finding:
    code: str                       # 原因碼；有效的那一下是 VALID（記餘裕）
    joint: str | None
    measured: float | None
    limit: float | None
    delta: float | None             # measured − limit
    unit: str                       # deg / s / score / ratio / px / visibility
    t: float | None
    key_ts: tuple[float, ...]       # 給重播與截圖用的時間點
    text_key: str                   # i18n 鍵
    status: str | None = None       # LOST_TRACKING：主角鎖定狀態


@dataclass(frozen=True)
class RepExplanation:
    index: int
    valid: bool
    signal: str
    progress: float | None = None   # 幅度做到目標的幾成（0–1）；沒量完或沒有幅度門檻時為 None
    findings: list[Finding] = field(default_factory=list)

    def as_dict(self) -> dict:
        def clean(v):
            if isinstance(v, float):
                return round(v, 4)
            return [clean(x) for x in v] if isinstance(v, (list, tuple)) else v

        return {"index": self.index, "valid": self.valid, "signal": self.signal,
                "progress": clean(self.progress),
                "findings": [{k: clean(v) for k, v in asdict(f).items()} for f in self.findings]}


def primary(findings: list[dict]) -> dict | None:
    """一次只講一個原因：先講沒量完（後面的數字都不算數），再講安全，再講幅度，最後才是節奏。"""
    def rank(f: dict) -> int:
        code = f["code"]
        if code in UNMEASURED_CODES:
            return 0
        return {"HALF_REP": 2, "TIMEOUT": 3, "BOUNCING": 4, "TOO_FAST": 5}.get(code, 1)
    return min(findings, key=rank, default=None)


def _finding(code, joint, measured, limit, unit, t, key_ts, text_key, status=None) -> Finding:
    delta = None if measured is None or limit is None else measured - limit
    return Finding(code, joint, measured, limit, delta, unit, t, tuple(key_ts), text_key, status)


def from_missing(m: Missing, key_ts: Iterable[float] = ()) -> Finding:
    """這一幀（或這段中斷）為什麼沒有訊號。"""
    key = f"explain.{m.code}"
    if m.tracking:
        key += ".nobody" if m.joint is None else ".joint"
    return _finding(m.code, m.joint, m.measured, m.limit, m.unit, m.t, key_ts, key, m.status)


def signal_part(signal: str) -> tuple[str | None, str]:
    """計數訊號 → (關節, 單位)。"""
    if signal.startswith("leg_raise"):
        return "hip", "deg"
    if signal.startswith("jack"):
        return "arms_legs", "score"
    for joint in ("knee", "elbow", "hip"):
        if f"{joint}_angle" in signal:
            return joint, "deg"
    return None, ""


def explain(rep, cfg, detections: Iterable[Detection] = ()) -> RepExplanation:
    """rep = RepResult；cfg = 這一組實際使用的 FsmCfg（已含變化卡覆寫）。"""
    joint, unit = signal_part(cfg.signal)
    key_ts = tuple(sorted({rep.t_start, rep.t_min, rep.t_end}))
    out: list[Finding] = []
    if rep.valid and joint is not None:
        out.append(_finding("VALID", joint, rep.rom_min, cfg.bottom_enter, unit, rep.t_min, key_ts,
                            f"explain.VALID.{joint}"))
    for code in rep.reasons:
        if code == "HALF_REP" and joint is None:                       # 波比跳：少了哪個階段
            stage = BURPEE_MISSING.get(rep.stage or "", "stage")
            out.append(_finding(code, None, None, None, "", rep.t_end, key_ts, f"explain.HALF_REP.{stage}"))
        elif code == "HALF_REP":
            out.append(_finding(code, joint, rep.rom_min, cfg.bottom_enter, unit, rep.t_min, key_ts,
                                f"explain.HALF_REP.{joint}"))
        elif code == "BOUNCING":
            out.append(_finding(code, joint, rep.ecc_s, cfg.min_ecc_s, "s", rep.t_min, key_ts, "explain.BOUNCING"))
        elif code == "TOO_FAST":
            out.append(_finding(code, joint, rep.con_s, cfg.min_con_s, "s", rep.t_min, key_ts, "explain.TOO_FAST"))
        elif code == "TIMEOUT":
            key = "explain.TIMEOUT"                                    # 開合跳逾時就是沒有收回來
            if cfg.signal.startswith("jack"):
                key += ".jack_cross" if cfg.signal == "jack_cross" else ".jack"
            out.append(_finding(code, None, rep.t_end - rep.t_start, cfg.max_rep_s, "s", rep.t_end, key_ts, key))
        elif code in UNMEASURED_CODES:
            out.append(from_missing(rep.cause or Missing(code), key_ts))
        else:                                                          # 偵測器違規
            d = next((d for d in detections if d.code == code and rep.t_start <= d.t_confirm <= rep.t_end), None)
            part, u = DETECTOR_JOINT.get(code, (None, ""))
            out.append(_finding(code, part, d and d.value, d and d.threshold, u, d and d.t_confirm,
                                (d.t_onset, d.t_confirm) if d else key_ts, f"explain.{code}"))
    progress = None
    if joint is not None and rep.rom_max > cfg.bottom_enter and not UNMEASURED_CODES & set(rep.reasons):
        progress = min(1.0, (rep.rom_max - rep.rom_min) / (rep.rom_max - cfg.bottom_enter))
    return RepExplanation(rep.index, rep.valid, cfg.signal, progress, out)
