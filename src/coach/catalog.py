"""變化目錄（v1 程式碼包 A；02 §4.1、03 §1）：一張卡 = 一個 VariationSpec。

    from coach.catalog import load_catalog
    cat = load_catalog()                 # 讀 catalog/*.yaml，並做全部的交叉檢查
    spec = cat["pu_incline"]

原則 11：一張卡的示範、驗證範圍、提示全部來自同一個 VariationSpec。這裡只放「工程參數」
（旋鈕目標、視角、FSM 覆寫、偵測器、示範人偶參數）；肌群、名稱、說明來自知識包（程式碼包 B 合併）。

載入時的檢查（tests/test_catalog.py 也會跑）：
    * cue ID（intro_cue、cue_low、cue_high）存在於兩語言 cue 庫
    * 旋鈕 metric 已註冊（features/core.py 的 FEATURE_REGISTRY，或 rep:rom_min / rep:ecc_s）
    * 量測時的視角對每個旋鈕 metric 在視角合約中至少是 degraded（不然那個旋鈕永遠「無法判斷」）
    * detectors 都有實作；fsm_overrides 合併後仍是合法的 FsmCfg；demo 的鍵都是 RigParams 欄位
"""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from coach.core.paths import REPO_ROOT

CATALOG_DIR = REPO_ROOT / "catalog"
REP_METRICS = {"rep:rom_min", "rep:ecc_s"}
View = Literal["lateral", "oblique", "oblique_lateral", "frontal"]
# 每種擺位檢查合約的代表角度（setup 合格區間往內縮一點）
VIEW_PROBE_DEG: dict[str, tuple[float, ...]] = {
    "frontal": (5.0, 20.0), "oblique": (35.0, 55.0), "oblique_lateral": (50.0, 60.0),
    "lateral": (70.0, 85.0)}
KNOB_ORDER = ("contact", "incline", "width", "rom", "tempo")   # 一次只修一件事：依此順序
DEMO_EXTRA_KEYS = {"depths", "period_s", "motion"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnobTarget(Strict):
    knob: Literal["contact", "incline", "width", "rom", "tempo"]
    metric: str                     # 特徵名（例 support_incline_deg）或 rep 指標（rep:rom_min、rep:ecc_s）
    expect: tuple[float, float]
    phase: Literal["setup", "rep"]  # setup：起始姿勢量（靜態旋鈕；width 另在每下頂端檢查漂移）
    cue_low: str | None = None      # 低於範圍時的 L3 提示
    cue_high: str | None = None

    @model_validator(mode="after")
    def _check(self) -> KnobTarget:
        if not self.expect[0] < self.expect[1]:
            raise ValueError(f"{self.knob}: expect must be (lo, hi) with lo < hi, got {self.expect}")
        if self.phase == "rep" and not self.metric.startswith("rep:"):
            raise ValueError(f"{self.knob}: phase 'rep' needs a rep: metric, got {self.metric}")
        if self.phase == "setup" and self.metric.startswith("rep:"):
            raise ValueError(f"{self.knob}: rep metric {self.metric} cannot be measured at setup")
        return self


class VariationSpec(Strict):
    id: str
    exercise: Literal["pushup", "squat", "plank", "burpee", "leg_raise", "jack"]
    axis: Literal["base", "difficulty", "muscle"]
    difficulty: int = Field(ge=1, le=5)
    beginner: bool = False
    mvp: bool = True
    equipment: list[str] = []
    view: View                      # 計數時的擺位
    setup_view: View | None = None  # 兩段式（E2）：靜態旋鈕在這個擺位量，量完再轉到 view 計數
    intro_cue: str
    knobs: list[KnobTarget] = []
    fsm_overrides: dict[str, Any] = {}
    hold_overrides: dict[str, Any] = {}
    detectors: list[str] = []
    detector_overrides: dict[str, dict[str, Any]] = {}
    demo: dict[str, Any] = {}
    notes: str = ""
    # ↓ 知識欄位：由知識包合併進來（程式碼包 B），catalog 裡不寫
    names: dict[str, str] = {}
    muscles: list[dict] = []
    how_to: dict[str, list[str]] = {}
    cautions: list[dict] = []
    evidence: list[dict] = []
    review_status: Literal["draft", "reviewed", "pending"] = "draft"

    @property
    def two_stage(self) -> bool:
        return self.setup_view is not None and self.setup_view != self.view

    def for_setup(self, side_only_squat: bool):
        """Use a session-local card. Foot spacing is unreliable in a lateral view."""
        if side_only_squat and self.exercise == "squat" and self.two_stage:
            return self.model_copy(update={
                "setup_view": None,
                "knobs": [k for k in self.knobs if k.metric != "stance_width_ratio_sh"],
            })
        return self

    def setup_knobs(self) -> list[KnobTarget]:
        return sorted((k for k in self.knobs if k.phase == "setup"),
                      key=lambda k: KNOB_ORDER.index(k.knob))

    def rep_knobs(self, slow_eccentric: bool = False) -> list[KnobTarget]:
        ks = [k for k in self.knobs if k.phase == "rep" and (k.knob != "tempo" or slow_eccentric)]
        return sorted(ks, key=lambda k: KNOB_ORDER.index(k.knob))

    def rig_params(self) -> dict[str, Any]:
        return {k: v for k, v in self.demo.items() if k not in DEMO_EXTRA_KEYS}


class CatalogError(ValueError):
    pass


class Catalog(dict[str, VariationSpec]):
    knowledge_report = None          # coach.kb.merge.MergeReport（load_catalog_with_knowledge 設定）

    def by_exercise(self, exercise: str) -> list[VariationSpec]:
        return sorted((v for v in self.values() if v.exercise == exercise),
                      key=lambda v: (v.axis != "difficulty", v.difficulty, v.id))


def load_catalog(path: Path = CATALOG_DIR, check: bool = True) -> Catalog:
    cat = Catalog()
    for f in sorted(path.glob("*.yaml")):
        raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        for item in raw.get("variations", []):
            try:
                spec = VariationSpec(**item)
            except Exception as e:  # pydantic.ValidationError → 帶上檔名
                raise CatalogError(f"{f.name}: invalid variation {item.get('id')!r}:\n{e}") from e
            if spec.id in cat:
                raise CatalogError(f"duplicate variation id {spec.id!r} ({f.name})")
            cat[spec.id] = spec
    if check:
        problems = check_catalog(cat)
        if problems:
            raise CatalogError("catalog check failed:\n  " + "\n  ".join(problems))
    return cat


def fsm_signal(spec: VariationSpec, cfg) -> str | None:
    base = cfg.engine.fsm.get(spec.exercise)
    if base is None:
        return None
    return spec.fsm_overrides.get("signal", base.signal)


def check_catalog(cat: Catalog, cfg=None, contract=None) -> list[str]:
    from coach import i18n
    from coach.core.config import FsmCfg, HoldCfg, load_config
    from coach.engine.detectors import BUILDERS
    from coach.engine.view_contract import ViewContract
    from coach.features.core import FEATURE_REGISTRY
    from coach.sim.rig import RigParams

    cfg = cfg or load_config(profile="synthetic")
    vc = contract or ViewContract.load()
    zh, en = i18n.cues("zh_TW"), i18n.cues("en")
    rig_keys = {f.name for f in fields(RigParams)}
    out: list[str] = []
    for s in cat.values():
        p = f"{s.id}:"
        cues = [s.intro_cue] + [c for k in s.knobs for c in (k.cue_low, k.cue_high) if c]
        for c in cues:
            if c not in zh or c not in en:
                out.append(f"{p} cue {c!r} missing in zh_TW/en cue bank")
        for code in s.detectors:
            if code not in BUILDERS:
                out.append(f"{p} detector {code!r} has no implementation")
            if code not in cfg.engine.detectors:
                out.append(f"{p} detector {code!r} has no engine.detectors config")
        for code in s.detector_overrides:
            if code not in s.detectors:
                out.append(f"{p} detector_overrides for {code!r} which is not enabled")
        if s.exercise in cfg.engine.fsm:
            try:
                FsmCfg(**(cfg.engine.fsm[s.exercise].model_dump() | s.fsm_overrides))
            except Exception as e:  # noqa: BLE001
                out.append(f"{p} fsm_overrides invalid: {e}")
        if s.exercise in cfg.engine.hold:
            try:
                HoldCfg(**(cfg.engine.hold[s.exercise].model_dump() | s.hold_overrides))
            except Exception as e:  # noqa: BLE001
                out.append(f"{p} hold_overrides invalid: {e}")
        for k in set(s.demo) - rig_keys - DEMO_EXTRA_KEYS:
            out.append(f"{p} demo key {k!r} is not a RigParams field")
        sig = fsm_signal(s, cfg)
        for k in s.knobs:
            if k.metric.startswith("rep:"):
                if k.metric not in REP_METRICS:
                    out.append(f"{p} unknown rep metric {k.metric!r}")
                    continue
                metric, view = sig, s.view          # rep 指標來自 FSM 主訊號，在計數擺位量
            else:
                if k.metric not in FEATURE_REGISTRY:
                    out.append(f"{p} metric {k.metric!r} is not a registered feature")
                    continue
                metric, view = k.metric, (s.setup_view or s.view)
            if k.knob == "tempo" or metric is None:
                continue                            # 時間量測與視角無關
            for phi in VIEW_PROBE_DEG[view]:
                try:
                    mode = vc.can_diagnose(s.exercise, metric, phi, 1.0)
                except KeyError:
                    out.append(f"{p} view contract has no entry for {s.exercise}/{metric}")
                    break
                if mode == "off":
                    out.append(f"{p} knob {k.knob} ({metric}) is 'off' at {phi:.0f} deg "
                               f"in view {view}")
    return out


VIEW_YAW = {"lateral": 90.0, "oblique": 45.0, "oblique_lateral": 55.0, "frontal": 0.0}


def variation_cli(variation_id: str, catalog: Catalog | None = None) -> list[str]:
    """CLI／測試共用：把一張卡轉成 config dotlist（exercise、view）。"""
    spec = (catalog or load_catalog())[variation_id]
    return [f"session.variation={spec.id}", f"session.exercise={spec.exercise}",
            f"session.view={spec.view}"]


def synthetic_overrides(spec: VariationSpec, syn_cfg) -> dict[str, Any]:
    """合成來源用：依卡片的 demo 參數產生 RigParams 覆寫、深度序列與（兩段式的）轉身時程。"""
    rig = dict(spec.rig_params())
    rig.setdefault("yaw_deg", VIEW_YAW[spec.setup_view or spec.view])
    out: dict[str, Any] = {"rig": rig}
    if "depths" in spec.demo:
        out["depths"] = list(spec.demo["depths"])
    if "period_s" in spec.demo:
        out["period_s"] = float(spec.demo["period_s"])
    if spec.exercise in ("burpee", "leg_raise", "jack"):
        out["stand_s"] = max(float(syn_cfg.stand_s), 3.0)
    if spec.setup_knobs():
        out["stand_s"] = max(float(syn_cfg.stand_s), 3.5)        # 等處方確認做完才開始動
    if spec.two_stage:
        y0, y1 = VIEW_YAW[spec.setup_view], VIEW_YAW[spec.view]
        out["yaw_schedule"] = [[0.0, y0], [3.0, y0], [4.0, y1]]   # 3–4 s 之間轉身
        out["stand_s"] = max(float(syn_cfg.stand_s), 6.0)
    return out
