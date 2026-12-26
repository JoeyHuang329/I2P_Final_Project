"""v4 L1：goal_taxonomy.yaml 要和肌群詞彙表、目錄一致。加卡或改肌群之後，這裡會指出表要跟著改哪裡。"""

import re
from collections import defaultdict

import pytest
from pydantic import ValidationError

from coach.kb import load_catalog_with_knowledge, load_muscles
from coach.kb.taxonomy import Region, load_taxonomy

TAX = load_taxonomy()
CAT = load_catalog_with_knowledge()
CJK = re.compile(r"[\u4e00-\u9fff]")


def trained(role):
    out = defaultdict(set)
    for c in CAT.values():
        for m in c.muscles:
            if m["role"] == role:
                out[m["id"]].add(c.id)
    return out


PRIMARY, SECONDARY = trained("primary"), trained("secondary")
# (名稱, 肌群, unsupported)：回問的選項，以及不必回問的部位
TARGETS = [(f"{r}.{o.id}", o.muscles, o.unsupported) for r, x in TAX.regions.items() if x.clarify
           for o in x.clarify.options]
TARGETS += [(r, x.muscles, x.unsupported) for r, x in TAX.regions.items() if not x.clarify]
IDS = [t[0] for t in TARGETS]


def test_regions_and_avoid_rules_are_the_planned_ones():
    assert set(TAX.regions) == {"core", "arms", "legs", "chest", "back", "full_body"}
    assert set(TAX.avoid) == {"knee", "wrist", "jump"}
    assert {n for n, _, u in TARGETS if u} == {"arms.biceps", "legs.hamstrings", "back"}


@pytest.mark.parametrize("name,muscles,unsupported", TARGETS, ids=IDS)
def test_target_matches_the_catalog(name, muscles, unsupported):
    assert set(muscles) <= set(load_muscles()) and len(set(muscles)) == len(muscles)
    for m in muscles:
        if unsupported:
            assert not PRIMARY[m], f"{m} now has a primary card {PRIMARY[m]}: remove 'unsupported'"
        else:
            assert PRIMARY[m], f"no card trains {m} as a primary muscle"


@pytest.mark.parametrize("name,muscles,unsupported", [t for t in TARGETS if t[2]], ids=[t[0] for t in TARGETS if t[2]])
def test_closest_cards_really_train_it_as_secondary(name, muscles, unsupported):
    have = set().union(*(SECONDARY[m] for m in muscles))
    assert set(unsupported.closest) <= have
    assert bool(unsupported.closest) == bool(have)               # 有次要的卡就要提，沒有就不能硬推


def test_every_trained_muscle_can_be_asked_for():
    reachable = {m for _, muscles, _ in TARGETS for m in muscles}
    assert {m for m in PRIMARY if PRIMARY[m]} <= reachable


def test_option_ids_are_unique_within_a_region():
    for r in TAX.regions.values():
        ids = [o.id for o in r.clarify.options] if r.clarify else []
        assert len(set(ids)) == len(ids)


def bilingual(node):
    """每一個有 zh_TW／en 的節點。"""
    if isinstance(node, dict):
        if "zh_TW" in node or "en" in node:
            yield node
        for v in node.values():
            yield from bilingual(v)
    elif isinstance(node, list):
        for v in node:
            yield from bilingual(v)


def test_both_languages_everywhere():
    nodes = list(bilingual(TAX.model_dump(exclude_none=True)))
    assert len(nodes) > 40
    for n in nodes:
        zh, en = (x if isinstance(x, list) else [x] for x in (n["zh_TW"], n["en"]))
        assert all(CJK.search(x) for x in zh), n
        assert all(x.strip() and not CJK.search(x) for x in en), n


def test_keywords_do_not_point_to_two_places():
    seen = {}
    for lang in ("zh_TW", "en"):
        groups = {**{f"region:{k}": getattr(r.keywords, lang) for k, r in TAX.regions.items()},
                  **{f"avoid:{k}": getattr(a.keywords, lang) for k, a in TAX.avoid.items()}}
        for where, words in groups.items():
            for w in words:
                assert w == w.strip().lower() and seen.setdefault((lang, w), where) == where, w
    # 「手腕痛」不可以被當成想練手臂；「膝蓋」不可以被當成想練腿
    for a in TAX.avoid.values():
        for w in a.keywords.zh_TW:
            assert not [k for r in TAX.regions.values() for k in r.keywords.zh_TW if k in w], w


def test_direct_option_words_are_unique():
    for lang in ("zh_TW", "en"):
        words = [w for r in TAX.regions.values() if r.clarify for o in r.clarify.options if o.keywords
                 for w in getattr(o.keywords, lang)]
        assert len(set(words)) == len(words)


def test_avoid_rules_name_real_exercises_and_leave_something():
    exercises = {c.exercise for c in CAT.values()}
    for name, a in TAX.avoid.items():
        assert set(a.exclude_exercises) <= exercises and set(a.exclude_cards) <= set(CAT), name
    # 三個一起避開時，仍然有動作可以排
    left = [c for c in CAT.values() if not any(c.exercise in a.exclude_exercises or c.id in a.exclude_cards
                                               for a in TAX.avoid.values())]
    assert left


def test_no_jumping_rule_covers_every_jumping_card():
    quiet = {"bu_no_jump", "jj_step"}
    jumping = {c.id for c in CAT.values() if c.exercise in ("burpee", "jack")} - quiet
    assert set(TAX.avoid["jump"].exclude_cards) == jumping


def test_schema_rejects_a_region_with_both_or_neither():
    base = {"names": {"zh_TW": "胸", "en": "Chest"}, "keywords": {"zh_TW": ["胸"], "en": ["chest"]}}
    q = {"question": base["names"], "options": [
        {"id": x, "zh_TW": "胸", "en": "x", "muscles": ["chest"]} for x in ("a", "b")]}
    for extra in ({}, {"muscles": ["chest"], "clarify": q}, {"muscles": ["chest"], "unknown": 1}):
        with pytest.raises(ValidationError):
            Region(**base, **extra)
