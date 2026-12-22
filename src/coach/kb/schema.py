"""知識包 schema（07 §3）。結構錯誤由 pydantic 擋下；跨欄位的規則在 validate.py。

extra="forbid"：07 §3.2 規定知識包不能放鏡頭端參數（目標範圍、視角、閾值…）。
多出來的欄位一律是 schema 錯誤——想改範圍請寫在 review.notes。
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from coach.core.paths import REPO_ROOT

MUSCLES_PATH = REPO_ROOT / "knowledge" / "muscles.yaml"
PACKS_DIR = REPO_ROOT / "knowledge" / "packs"

# 07 §5：封閉清單（新的變化請放 proposals:）
VARIATION_IDS = ("pu_wall", "pu_incline", "pu_knee", "pu_std", "pu_narrow", "pu_decline",
                 "sq_chair", "sq_std", "sq_wide", "sq_split", "sq_narrow",
                 "pl_knee", "pl_std", "pl_side", "pl_long", "pl_leglift",
                 "bu_std", "bu_no_jump", "bu_pushup", "lr_double", "lr_single", "lr_bent", "jj_std", "jj_step", "jj_cross")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bilingual(Strict):
    zh_TW: str
    en: str


class Provenance(Strict):
    generator: Literal["vanilla_claude", "teammate_pipeline", "manual"]
    model: str | None = None
    prompt_version: str | None = None
    created: dt.date | str


class PackInfo(Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    provenance: Provenance
    notes: str = ""


class MuscleClaim(Strict):
    id: str
    role: Literal["primary", "secondary"]
    basis: Literal["emg", "biomech", "practice"]
    sources: list[str] = []


class CueRef(Strict):
    id: str
    track: Literal["reflex", "cognitive"]
    zh_TW: str
    en: str
    sources: list[str] = []


class ErrorClaim(Strict):
    code: str
    zh_TW: str
    en: str
    sources: list[str] = []


class Caution(Strict):
    zh_TW: str
    en: str
    sources: list[str] = []


class Review(Strict):
    status: Literal["draft", "reviewed"] = "draft"
    reviewer: str | None = None
    date: dt.date | str | None = None
    notes: str = ""


class VariationKnowledge(Strict):
    id: str
    names: Bilingual
    muscles: list[MuscleClaim] = []
    how_to: dict[Literal["zh_TW", "en"], list[str]] = {}
    cues: list[CueRef] = []
    common_errors: list[ErrorClaim] = []
    cautions: list[Caution] = []
    regressions: list[str] = []
    progressions: list[str] = []
    review: Review = Field(default_factory=Review)


class PackCue(Strict):
    """頂層 cues:（vanilla 包用來記錄 cue 文字的出處；執行期的 cue 庫是 knowledge/cues/*.yaml）。"""

    id: str
    track: Literal["reflex", "cognitive"]
    level: str | None = None
    zh_TW: str
    en: str
    sources: list[str] = []
    review: dict = {}
    new_in: str | None = None


class Source(Strict):
    id: str
    type: Literal["paper", "video", "blog", "book", "guideline"]
    title: str
    authors: str | None = None
    year: int | None = None
    url: str | None = None
    channel: str | None = None
    locator: str | None = None
    summary: str | None = None
    quote: str | None = None
    retrieved: dt.date | str | None = None


class Pack(Strict):
    schema_ver: Literal[1]
    pack: PackInfo
    variations: list[VariationKnowledge] = []
    proposals: list[VariationKnowledge] = []
    cues: list[PackCue] = []
    sources: list[Source] = []

    @property
    def is_vanilla(self) -> bool:
        return self.pack.provenance.generator == "vanilla_claude"

    def source_map(self) -> dict[str, Source]:
        return {s.id: s for s in self.sources}


def load_pack(path: Path) -> Pack:
    return Pack(**(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}))


def load_muscles(path: Path = MUSCLES_PATH) -> dict[str, dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["muscles"]


def json_schema() -> dict:
    return Pack.model_json_schema()
