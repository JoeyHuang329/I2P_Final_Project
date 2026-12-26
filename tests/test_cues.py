"""雙語字串與語音提示庫的紀律測試（T3.3）。"""

import unicodedata

import pytest

from coach import i18n


def test_ui_string_keys_match():
    zh, en = i18n.strings("zh_TW"), i18n.strings("en")
    assert set(zh) == set(en), set(zh) ^ set(en)


def test_cue_keys_match():
    zh, en = i18n.cues("zh_TW"), i18n.cues("en")
    assert set(zh) == set(en), set(zh) ^ set(en)


@pytest.mark.parametrize("kind", ["strings", "cues"])
def test_placeholders_match(kind):
    zh, en = getattr(i18n, kind)("zh_TW"), getattr(i18n, kind)("en")
    for k in zh:
        a = zh[k] if kind == "strings" else zh[k]["text"]
        b = en[k] if kind == "strings" else en[k]["text"]
        assert i18n.placeholders(a) == i18n.placeholders(b), k


def _zh_len(s: str) -> int:
    return sum(1 for ch in s if not unicodedata.category(ch).startswith("P") and not ch.isspace())


def test_reflex_cues_are_short_and_levelled():
    zh, en = i18n.cues("zh_TW"), i18n.cues("en")
    for k, v in zh.items():
        assert v["track"] in ("reflex", "cognitive"), k
        assert v["track"] == en[k]["track"], k
        if v["track"] == "reflex":
            assert v.get("level") in ("L0", "L1", "L2", "L3"), k
            assert v["level"] == en[k]["level"], k
            assert _zh_len(v["text"]) <= 12, (k, v["text"])
            assert len(en[k]["text"].split()) <= 8, (k, en[k]["text"])


def test_detector_cues_exist():
    from coach.core.config import load_config

    cfg = load_config()
    for code, d in cfg.engine.detectors.items():
        assert d.cue in i18n.cues("zh_TW"), code
        assert i18n.cues("zh_TW")[d.cue]["track"] == "reflex", code


def test_every_reason_code_is_translated():
    """架機檢核與 FSM 會吐出的 reason 代碼，畫面上都要有翻譯（漏了會顯示 key 本身）。"""
    import re
    from pathlib import Path

    src = Path(i18n.REPO_ROOT, "src", "coach", "engine", "setup_check.py").read_text("utf-8")
    codes = set(re.findall(r'"(too_\w+|out_of_frame|joints_not_visible|not_standing|tilted|'
                           r'turn_more_\w+|unstable_keypoints|nobody|others_in_frame|'
                           r'single_pose_mode|no_view_estimate|needs_standing_calibration)"', src))
    from coach.features.core import POSTURE_CODES

    codes |= {*POSTURE_CODES, "HALF_REP", "BOUNCING", "TOO_FAST", "LOST_TRACKING", "TIMEOUT", "SAG", "PIKE",
              "OUT_OF_POSITION"}
    for c in codes:
        assert f"reason.{c}" in i18n.strings("zh_TW"), c


def test_t_fallbacks_and_toggle():
    i18n.set_lang("zh_TW")
    assert i18n.t("no.such.key") == "no.such.key"
    assert i18n.t("hold.breaks", n=3).count("3") == 1
    assert i18n.toggle() == "en"
    assert i18n.t("setup.title") == "SETUP CHECK"
    assert i18n.cue_text("cue_pl_sag").startswith("Lift")
    i18n.set_lang("zh_TW")
    with pytest.raises(ValueError):
        i18n.set_lang("fr")
