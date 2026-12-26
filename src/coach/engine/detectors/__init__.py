"""偵測器（W3：棒式塌腰 PL_SAG；v1：伏地挺身塌腰 PU_SAG、深蹲膝內夾 SQ_VALGUS）。"""

from coach.engine.detectors.base import Detection, TimedDetector
from coach.engine.detectors.pl_sag import build_pl_sag
from coach.engine.detectors.pu_sag import build_pu_sag
from coach.engine.detectors.sq_valgus import build_sq_valgus

BUILDERS = {"PL_SAG": build_pl_sag, "PU_SAG": build_pu_sag, "SQ_VALGUS": build_sq_valgus}

__all__ = ["BUILDERS", "Detection", "TimedDetector", "build_detectors"]


def build_detectors(engine_cfg, exercise: str, only: list[str] | None = None,
                    overrides: dict[str, dict] | None = None) -> dict[str, TimedDetector]:
    """依 config 建立這個動作要用的偵測器。enabled: auto 在 W4 接上能力探測；W3 視同 requires 為空才開。"""
    out: dict[str, TimedDetector] = {}
    for code, dcfg in engine_cfg.detectors.items():
        if dcfg.enabled is False or (dcfg.enabled == "auto" and dcfg.requires):
            continue
        if dcfg.exercises and exercise not in dcfg.exercises:
            continue
        if only is not None and code not in only:          # v1：變化卡指定要開哪些偵測器
            continue
        if code not in BUILDERS:
            raise KeyError(f"engine.detectors.{code}: no implementation yet (known: {sorted(BUILDERS)})")
        if overrides and code in overrides:
            dcfg = dcfg.model_copy(update=overrides[code])
        out[code] = BUILDERS[code](dcfg)
    return out
