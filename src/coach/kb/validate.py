"""知識包驗證器（07 §7）。

硬錯誤（CI 擋 PR）：schema 錯誤、未知的肌群或變化 ID、沒有出處的主張、basis: emg 卻沒有論文、
引文過長、缺語言、反射軌提示過長、簡體字、醫療宣稱、引用不存在的 cue ID（新 cue 只能放 proposals，F8）。
警告（作者決定）：主要肌群只有一個出處、認知軌提示過長、「只練／isolates」等措辭、
reviewed 卻沒有 reviewer、與 vanilla 包 emg 條目的角色不一致（diff 時才比）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from coach.core.paths import REPO_ROOT
from coach.kb.schema import VARIATION_IDS, Pack, load_muscles, load_pack

REFLEX_ZH_MAX, REFLEX_EN_MAX = 12, 8
COGNITIVE_ZH_MAX, COGNITIVE_EN_MAX = 40, 25
QUOTE_MAX, SUMMARY_MAX = 25, 60
RULES_PATH = REPO_ROOT / "knowledge" / "kb_rules.yaml"
_rules = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
SIMPLIFIED = set(_rules["simplified"])
MEDICAL = re.compile(r"\b(" + "|".join(_rules["medical_en"]) + r")\b|" + "|".join(_rules["medical_zh"]), re.I)
ABSOLUTE = re.compile(r"\b(" + "|".join(_rules["absolute_en"]) + r")\b|" + "|".join(_rules["absolute_zh"]), re.I)
PUNCT = re.compile(r"[\s，。、！？；：「」『』（）,.!?;:'\"()\-—…]")


def zh_len(s: str) -> int:
    return len(PUNCT.sub("", s))


def en_words(s: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", s))


def words(s: str) -> int:
    """引文／摘要的字數：英文以詞計、中日韓以字計。"""
    return en_words(s) + sum(0x4E00 <= ord(ch) <= 0x9FFF for ch in s)


@dataclass
class ValidationReport:
    path: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def text(self) -> str:
        lines = [f"{'OK' if self.ok else 'FAIL'}  {self.path}  {self.stats}"]
        lines += [f"  ERROR   {e}" for e in self.errors]
        lines += [f"  warning {w}" for w in self.warnings]
        return "\n".join(lines)


def validate_file(path: Path, cue_bank: dict[str, dict] | None = None) -> ValidationReport:
    rep = ValidationReport(path=str(path))
    try:
        pack = load_pack(path)
    except ValidationError as e:
        rep.errors += [f"schema: {'.'.join(str(x) for x in err['loc'])}: {err['msg']}"
                       for err in e.errors()]
        return rep
    except Exception as e:  # noqa: BLE001 — YAML 語法錯誤等
        rep.errors.append(f"cannot read: {e}")
        return rep
    return validate_pack(pack, rep, cue_bank)


def _cue_bank() -> dict[str, dict]:
    from coach import i18n

    zh = i18n.cues("zh_TW")
    return {k: v for k, v in zh.items()}


def validate_pack(pack: Pack, rep: ValidationReport | None = None,
                  cue_bank: dict[str, dict] | None = None) -> ValidationReport:
    rep = rep or ValidationReport(path=pack.pack.id)
    E, W = rep.errors.append, rep.warnings.append
    muscles = load_muscles()
    srcs = pack.source_map()
    bank = cue_bank if cue_bank is not None else _cue_bank()

    def texts(where: str, zh: str, en: str) -> None:
        if not zh.strip() or not en.strip():
            E(f"{where}: both zh_TW and en are required")
        bad = sorted(set(zh) & SIMPLIFIED)
        if bad:
            E(f"{where}: zh_TW looks like Simplified Chinese ({''.join(bad)}); use Traditional (Taiwan)")
        for s in (zh, en):
            if MEDICAL.search(s):
                E(f"{where}: medical claim wording ({MEDICAL.search(s).group(0)!r}) is not allowed")
            if ABSOLUTE.search(s):
                W(f"{where}: avoid 'isolates/only trains' wording ({ABSOLUTE.search(s).group(0)!r}); "
                  "say 'uses … more than the standard version'")

    def cited(where: str, ids: list[str]) -> None:
        if not ids:
            E(f"{where}: no source")
        for sid in ids:
            if sid not in srcs:
                E(f"{where}: source {sid!r} is not in sources:")

    seen: set[str] = set()
    for group, items in (("variations", pack.variations), ("proposals", pack.proposals)):
        for v in items:
            p = f"{group}.{v.id}"
            if group == "variations":
                if v.id not in VARIATION_IDS:
                    E(f"{p}: unknown variation id (closed list, 07 §5); put new ones under proposals:")
                if v.id in seen:
                    E(f"{p}: duplicate id")
                seen.add(v.id)
            texts(f"{p}.names", v.names.zh_TW, v.names.en)
            for lang in ("zh_TW", "en"):
                steps = v.how_to.get(lang, [])
                if not 2 <= len(steps) <= 4:
                    E(f"{p}.how_to.{lang}: needs 2-4 steps, got {len(steps)}")
            for zh, en in zip(v.how_to.get("zh_TW", []), v.how_to.get("en", []), strict=False):
                texts(f"{p}.how_to", zh, en)
            for m in v.muscles:
                mp = f"{p}.muscles.{m.id}"
                if m.id not in muscles:
                    E(f"{mp}: unknown muscle id (vocabulary: knowledge/muscles.yaml)")
                cited(mp, m.sources)
                if m.basis == "emg" and not any(srcs.get(s) is not None and srcs[s].type == "paper"
                                                for s in m.sources):
                    E(f"{mp}: basis emg needs at least one source with type: paper")
                if m.role == "primary" and len(m.sources) == 1:
                    W(f"{mp}: primary muscle with a single source")
            if len({m.id for m in v.muscles}) != len(v.muscles):
                E(f"{p}.muscles: the same muscle is listed twice")
            for e in v.common_errors:
                cited(f"{p}.common_errors.{e.code}", e.sources)
                texts(f"{p}.common_errors.{e.code}", e.zh_TW, e.en)
            for i, c in enumerate(v.cautions):
                cited(f"{p}.cautions[{i}]", c.sources)
                texts(f"{p}.cautions[{i}]", c.zh_TW, c.en)
            for c in v.cues:
                if group == "variations" and c.id not in bank:
                    E(f"{p}.cues.{c.id}: unknown cue id; new cues go under proposals: (F8)")
                _cue_len(f"{p}.cues.{c.id}", c.track, c.zh_TW, c.en, E, W)
                cited(f"{p}.cues.{c.id}", c.sources)
            for ref in v.regressions + v.progressions:
                if ref not in VARIATION_IDS:
                    E(f"{p}: regression/progression {ref!r} is not a known variation id")
            if v.review.status == "reviewed" and not v.review.reviewer:
                W(f"{p}.review: status reviewed but no reviewer")
    for c in pack.cues:
        if c.id not in bank:
            E(f"cues.{c.id}: unknown cue id (runtime bank: knowledge/cues/*.yaml)")
        _cue_len(f"cues.{c.id}", c.track, c.zh_TW, c.en, E, W)
        texts(f"cues.{c.id}", c.zh_TW, c.en)
    for s in pack.sources:
        if s.quote and words(s.quote) > QUOTE_MAX:
            E(f"sources.{s.id}.quote: {words(s.quote)} words > {QUOTE_MAX} (copyright; paraphrase instead)")
        if s.summary and words(s.summary) > SUMMARY_MAX:
            E(f"sources.{s.id}.summary: {words(s.summary)} words > {SUMMARY_MAX}")
        if s.type == "video" and not s.locator:
            W(f"sources.{s.id}: video without locator (timestamp)")
    rep.stats = {"variations": len(pack.variations), "proposals": len(pack.proposals),
                 "sources": len(pack.sources), "cues": len(pack.cues)}
    return rep


def _cue_len(where: str, track: str, zh: str, en: str, E, W) -> None:
    if track == "reflex":
        if zh_len(zh) > REFLEX_ZH_MAX or en_words(en) > REFLEX_EN_MAX:
            E(f"{where}: reflex cue too long (zh {zh_len(zh)}/{REFLEX_ZH_MAX} chars, "
              f"en {en_words(en)}/{REFLEX_EN_MAX} words); must be spoken in ~1.5 s")
    elif zh_len(zh) > COGNITIVE_ZH_MAX or en_words(en) > COGNITIVE_EN_MAX:
        W(f"{where}: cognitive cue long (zh {zh_len(zh)}/{COGNITIVE_ZH_MAX}, "
          f"en {en_words(en)}/{COGNITIVE_EN_MAX})")
