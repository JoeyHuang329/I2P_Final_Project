"""知識包（v1 程式碼包 B；07 §7 的驗證器與 §10 的合併規則）。"""

from pathlib import Path

from coach.kb import load_catalog_with_knowledge, load_packs, merge_packs, validate_file
from coach.kb.schema import PACKS_DIR, json_schema, load_pack

FIX = PACKS_DIR / "_fixtures"


def test_vanilla_pack_validates_without_errors():
    r = validate_file(PACKS_DIR / "vanilla_v0.yaml")
    assert r.ok, r.text()
    assert r.stats["variations"] == 16 and r.stats["cues"] == 97


def test_bad_fixture_hits_every_hard_rule():
    r = validate_file(FIX / "bad_pack.yaml")
    msg = "\n".join(r.errors)
    for needle in ("unknown muscle id", "basis emg needs", "no source", "needs 2-4 steps",
                   "unknown cue id", "reflex cue too long", "Simplified Chinese", "medical claim",
                   "unknown variation id", "quote"):
        assert needle in msg, (needle, msg)


def test_schema_rejects_camera_side_fields(tmp_path):
    p = tmp_path / "x.yaml"
    p.write_text((FIX / "teammate_ok.yaml").read_text(encoding="utf-8").replace(
        "  - id: pu_std\n", "  - id: pu_std\n    knobs: [{metric: hand_width_ratio}]\n"),
        encoding="utf-8")
    r = validate_file(p)
    assert not r.ok and any("knobs" in e for e in r.errors)      # 07 §3.2：鏡頭端參數不能進知識包


def test_merge_priority_and_conflict():
    van, team = load_pack(PACKS_DIR / "vanilla_v0.yaml"), load_pack(FIX / "teammate_ok.yaml")
    rep = merge_packs([van, team])
    n = rep.variations["pu_narrow"]
    assert n.origin["names"] == "teammate_fixture"              # 組員 reviewed ＞ vanilla draft
    assert n.status == "pending"                                # chest：vanilla emg primary vs 組員 secondary
    assert any(c.startswith("chest") for c in n.conflicts)
    s = rep.variations["pu_std"]
    assert s.origin["names"] == "vanilla_v0"                    # 組員 draft 不會出現在 app 裡
    assert s.status == "draft"


def test_catalog_gets_knowledge_fields():
    cat = load_catalog_with_knowledge()
    s = cat["pu_narrow"]
    assert s.names["zh_TW"] and s.names["en"] and s.how_to["en"]
    assert {m["id"] for m in s.muscles} >= {"triceps", "chest"}
    assert all("zh_TW" in m for m in s.muscles) and s.evidence
    assert all(v.names for v in cat.values())
    assert cat.knowledge_report.packs == ["vanilla_v0", "bodyweight_extension"]          # _fixtures/ 不會被載入


def test_load_packs_ignores_fixtures():
    assert [p.pack.id for p in load_packs()] == ["vanilla_v0", "bodyweight_extension"]


def test_json_schema_is_exportable():
    js = json_schema()
    assert "variations" in js["properties"] and "$defs" in js


def test_cli_validate_exit_codes():
    from coach.kb.__main__ import main
    assert main(["validate", str(PACKS_DIR / "vanilla_v0.yaml")]) == 0
    assert main(["validate", str(FIX / "bad_pack.yaml")]) == 1
    assert main(["diff", str(FIX / "teammate_ok.yaml")]) == 0
    assert Path(FIX).is_dir()
