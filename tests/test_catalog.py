"""變化目錄（v1 程式碼包 A；02 §4.1 的載入檢查）。"""

import pytest

from coach import i18n
from coach.catalog import (
    KNOB_ORDER,
    Catalog,
    VariationSpec,
    check_catalog,
    load_catalog,
    synthetic_overrides,
    variation_cli,
)
from coach.core.config import load_config

MVP_PUSHUP = ["pu_wall", "pu_incline", "pu_knee", "pu_std", "pu_narrow"]
MVP_SQUAT = ["sq_chair", "sq_std", "sq_wide", "sq_split"]
MVP_PLANK = ["pl_knee", "pl_std", "pl_side", "pl_long"]


@pytest.fixture(scope="module")
def cat():
    return load_catalog()


def test_twenty_two_mvp_cards(cat):
    extra = ["bu_std", "bu_no_jump", "bu_pushup", "lr_double", "lr_single", "lr_bent", "jj_std", "jj_step", "jj_cross"]
    assert sorted(cat) == sorted(MVP_PUSHUP + MVP_SQUAT + MVP_PLANK + extra)
    assert [v.id for v in cat.by_exercise("pushup")][0] == "pu_wall"   # 難度排在前


def test_cross_checks_pass(cat):
    assert check_catalog(cat) == []


def test_every_cue_exists_in_both_languages(cat):
    zh, en = i18n.cues("zh_TW"), i18n.cues("en")
    for v in cat.values():
        for c in [v.intro_cue] + [x for k in v.knobs for x in (k.cue_low, k.cue_high) if x]:
            assert c in zh and c in en, (v.id, c)


def test_pushup_and_squat_cards_have_rom_and_tempo(cat):
    for vid in MVP_PUSHUP + MVP_SQUAT:
        knobs = {k.knob for k in cat[vid].knobs}
        assert {"rom", "tempo"} <= knobs, vid
        assert knobs & {"incline", "width"}, vid        # 至少一個靜態旋鈕


def test_decisions_f4_f5(cat):
    inc = lambda vid: next(k.expect for k in cat[vid].knobs if k.knob == "incline")  # noqa: E731
    assert inc("pu_knee") == (-8.0, 10.0)                                   # F4
    assert any(k.knob == "contact" for k in cat["pu_knee"].knobs)           # F4
    assert inc("pu_incline") == (10.0, 32.0) and inc("pu_wall") == (45.0, 80.0)   # F5（掃描定案）


def test_two_stage_squats_follow_e2(cat):
    for vid in ("sq_chair", "sq_std", "sq_wide"):
        v = cat[vid]
        assert v.two_stage and v.setup_view == "frontal" and v.view == "lateral", vid
    assert not cat["sq_split"].two_stage


def test_tempo_only_when_slow(cat):
    v = cat["pu_std"]
    assert "tempo" not in {k.knob for k in v.rep_knobs(slow_eccentric=False)}
    assert "tempo" in {k.knob for k in v.rep_knobs(slow_eccentric=True)}
    order = [k.knob for k in v.setup_knobs() + v.rep_knobs(True)]
    assert order == sorted(order, key=KNOB_ORDER.index)


def test_bad_card_is_reported():
    bad = Catalog()
    bad["x"] = VariationSpec(id="x", exercise="pushup", axis="base", difficulty=3, view="lateral",
                             intro_cue="cue_no_such", detectors=["NOPE"],
                             knobs=[{"knob": "width", "metric": "hand_width_ratio",
                                     "expect": [0.4, 0.8], "phase": "setup"}],
                             fsm_overrides={"bottom_enter": 170})
    msgs = "\n".join(check_catalog(bad))
    assert "cue_no_such" in msgs and "NOPE" in msgs and "fsm_overrides" in msgs
    assert "'off'" in msgs              # 側面量不到手距：視角合約擋下來


def test_variation_cli_and_synthetic_overrides(cat):
    cli = variation_cli("sq_wide", cat)
    cfg = load_config(profile="synthetic", cli=cli)
    assert cfg.session.exercise == "squat" and cfg.session.variation == "sq_wide"
    ov = synthetic_overrides(cat["sq_wide"], cfg.source.synthetic)
    assert ov["rig"]["stance_width_ratio"] == 1.7 and ov["yaw_schedule"][0][1] == 0.0
    assert ov["stand_s"] >= 6.0
