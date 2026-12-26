"""知識包合併（07 §10）：欄位層級覆寫，**不靜默覆寫**。

優先序（每一個欄位分開比）：組員 reviewed（3）＞ vanilla reviewed（2）＞ vanilla draft（1）。
組員的 draft（0）不會出現在 app 裡，只出現在 diff 報表。
衝突：組員 reviewed 的肌群角色與 vanilla 的 emg 條目不同 → 這張卡標 pending，兩者都保留在報表，
由作者決定（review.status 改回 draft 或修正後再 reviewed）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from coach.kb.schema import PACKS_DIR, Pack, VariationKnowledge, load_muscles, load_pack

FIELDS = ("names", "muscles", "how_to", "common_errors", "cautions")


def rank(pack: Pack, v: VariationKnowledge) -> int:
    reviewed = v.review.status == "reviewed"
    if pack.is_vanilla:
        return 2 if reviewed else 1
    # The bundled extension is usable as a draft, never falsely marked reviewed.
    if pack.pack.id == "bodyweight_extension" and pack.pack.provenance.generator == "manual":
        return 3 if reviewed else 1
    return 3 if reviewed else 0


@dataclass
class MergedVariation:
    id: str
    fields: dict = field(default_factory=dict)          # 欄位 → 值（已轉成 dict）
    origin: dict[str, str] = field(default_factory=dict)  # 欄位 → pack id
    status: str = "draft"                               # draft | reviewed | pending
    conflicts: list[str] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)  # 被引用到的來源（給「這是哪些肌肉？」）


@dataclass
class MergeReport:
    packs: list[str] = field(default_factory=list)
    variations: dict[str, MergedVariation] = field(default_factory=dict)

    @property
    def conflicts(self) -> dict[str, list[str]]:
        return {k: v.conflicts for k, v in self.variations.items() if v.conflicts}


def load_packs(packs_dir: Path = PACKS_DIR) -> list[Pack]:
    """knowledge/packs/*.yaml（不含 _fixtures/）。vanilla 排第一。"""
    packs = [load_pack(p) for p in sorted(Path(packs_dir).glob("*.yaml"))]
    return sorted(packs, key=lambda p: (not p.is_vanilla, p.pack.id))


def merge_packs(packs: list[Pack]) -> MergeReport:
    rep = MergeReport(packs=[p.pack.id for p in packs])
    cands: dict[str, list[tuple[int, Pack, VariationKnowledge]]] = {}
    for p in packs:
        for v in p.variations:
            cands.setdefault(v.id, []).append((rank(p, v), p, v))
    for vid, cs in cands.items():
        cs = sorted(cs, key=lambda x: -x[0])
        mv = MergedVariation(id=vid)
        best_rank = 0
        for fname in FIELDS:
            for r, p, v in cs:
                val = getattr(v, fname)
                if r == 0 or not val:
                    continue
                mv.fields[fname] = val.model_dump() if hasattr(val, "model_dump") else \
                    [x.model_dump() if hasattr(x, "model_dump") else x for x in val] \
                    if isinstance(val, list) else val
                mv.origin[fname] = p.pack.id
                best_rank = max(best_rank, r)
                srcs = p.source_map()
                if fname == "muscles":
                    ids = {s for m in v.muscles for s in m.sources}
                    mv.evidence = [srcs[s].model_dump(mode="json") for s in sorted(ids) if s in srcs]
                break
        mv.status = "reviewed" if best_rank >= 2 else "draft"
        # 衝突：組員 reviewed 的角色 vs vanilla emg
        team = next((v for r, p, v in cs if r == 3), None)
        van = next((v for r, p, v in cs if p.is_vanilla), None)
        if team is not None and van is not None:
            vroles = {m.id: m.role for m in van.muscles if m.basis == "emg"}
            troles = {m.id: m.role for m in team.muscles}
            for mid, role in vroles.items():
                if troles.get(mid) not in (role,):
                    mv.conflicts.append(f"{mid}: vanilla(emg)={role} vs teammate={troles.get(mid)}")
        if mv.conflicts:
            mv.status = "pending"
        rep.variations[vid] = mv
    return rep


def enrich(catalog, report: MergeReport) -> None:
    """把合併結果寫進 VariationSpec 的知識欄位（names、muscles、how_to…）。"""
    muscles = load_muscles()
    for vid, spec in catalog.items():
        mv = report.variations.get(vid)
        if mv is None:
            continue
        f = mv.fields
        spec.names = dict(f.get("names", {}))
        spec.muscles = [m | {"zh_TW": muscles.get(m["id"], {}).get("zh_TW", m["id"]),
                             "en": muscles.get(m["id"], {}).get("en", m["id"])}
                        for m in f.get("muscles", [])]
        spec.how_to = {k: list(v) for k, v in f.get("how_to", {}).items()}
        spec.cautions = list(f.get("cautions", []))
        spec.evidence = list(mv.evidence)
        spec.review_status = mv.status


def load_catalog_with_knowledge(packs_dir: Path = PACKS_DIR, catalog_dir: Path | None = None):
    from coach.catalog import CATALOG_DIR, load_catalog

    cat = load_catalog(catalog_dir or CATALOG_DIR)
    rep = merge_packs(load_packs(packs_dir))
    enrich(cat, rep)
    cat.knowledge_report = rep
    return cat
