"""除錯 UI（T2.7 / W3）：疊圖函式在三個動作、兩種語言、架機與計數狀態下都不會丟例外。"""

import numpy as np
import pytest

from coach import i18n
from coach.app.overlay import draw_flash, draw_session, draw_status_line, render
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.core.config import load_config
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.plugins import load_all


@pytest.mark.parametrize("exercise,motion,extra", [
    ("squat", "squat", []),
    ("pushup", "pushup", []),
    ("plank", "plank", ["source.synthetic.sag_events=[[3,1.5,15]]"]),
])
@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_overlay_all_exercises_both_languages(exercise, motion, extra, lang):
    load_all()
    i18n.set_lang(lang)
    try:
        cfg = load_config(profile="synthetic", cli=[f"session.exercise={exercise}",
                                                    f"source.synthetic.motion={motion}",
                                                    "source.synthetic.seconds=5", *extra])
        src = FRAME_SOURCES.build(cfg.source, seed=0)
        pipe = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1))
        sess = SetSession(cfg)
        seen = set()
        for raw in src:
            st = pipe.step(raw)
            tick = sess.step(st)
            for mirror in (False, True):
                img = render(st, 30.0, 0, mirror, False, None)
                draw_session(img, sess, tick, mirror, now=raw.ts)
                draw_status_line(img, True, 2)
                if tick.cues:
                    draw_flash(img)
                assert img.shape == raw.bgr.shape and img.dtype == np.uint8
            seen.add(tick.state)
        assert seen == {"setup", "counting"}
    finally:
        i18n.set_lang("zh_TW")


@pytest.mark.parametrize("vid,extra", [
    ("pu_narrow", ["source.synthetic.rig={hand_width_ratio: 1.1}"]),   # 處方提示會出現
    ("sq_std", []),                                                     # 兩段式：prescribe → turn
])
@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_overlay_prescription_states(vid, extra, lang):
    from coach.catalog import load_catalog, synthetic_overrides, variation_cli

    load_all()
    i18n.set_lang(lang)
    try:
        cfg = load_config(profile="synthetic", cli=[*variation_cli(vid), "source.synthetic.seconds=8",
                                                    *extra])
        ov = synthetic_overrides(load_catalog()[vid], cfg.source.synthetic)
        src = FRAME_SOURCES.build(cfg.source, seed=0, variation=ov, exercise=cfg.session.exercise)
        pipe = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1))
        sess = SetSession(cfg)
        seen = set()
        for raw in src:
            st = pipe.step(raw)
            tick = sess.step(st)
            img = render(st, 30.0, 0, True, False, None)
            draw_session(img, sess, tick, True, now=raw.ts)
            seen.add(tick.state)
        assert "prescribe" in seen
        if vid == "sq_std":
            assert {"turn", "counting"} <= seen
    finally:
        i18n.set_lang("zh_TW")


def test_cjk_text_actually_drawn_when_font_available():
    from coach.app import text

    if not text.cjk_available():
        pytest.skip("no CJK font on this machine (Windows has msjh.ttc)")
    img = np.zeros((60, 300, 3), np.uint8)
    text.put_text(img, i18n.t("setup.title", lang="zh_TW"), (5, 40), 0.8, (255, 255, 255))
    assert img.sum() > 0


def test_without_a_chinese_font_only_the_picture_is_english(monkeypatch):
    """GitHub 的 Ubuntu 與雲端容器沒有中文字型：畫面上的字退回英文，網頁與事件的語言不可以跟著變。"""
    from coach.app import overlay, text

    monkeypatch.setattr(text, "font_path", lambda: None)
    drawn, real = [], text.put_text
    monkeypatch.setattr(overlay, "put_text", lambda img, s, *a, **k: (drawn.append(s), real(img, s, *a, **k)))
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat", "source.synthetic.seconds=6"])
    load_all()
    pipe, sess = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1)), SetSession(cfg)
    i18n.set_lang("zh_TW")
    for raw in FRAME_SOURCES.build(cfg.source, seed=0):
        st = pipe.step(raw)
        tick = sess.step(st)
        img = render(st, 30.0, 0, True, False, None)
        draw_session(img, sess, tick, True, now=raw.ts)
        draw_status_line(img, True, 2)
        assert i18n.get_lang() == "zh_TW"
    assert i18n.t("setup.title", "en") in " ".join(drawn) and not any("\u3000" <= ch for s in drawn for ch in s)
    assert i18n.t("setup.title") == i18n.strings("zh_TW")["setup.title"]


def test_language_block_is_undone_and_stays_in_its_thread():
    import threading

    i18n.set_lang("zh_TW")
    seen = []
    with pytest.raises(RuntimeError), i18n.using("en"):
        t = threading.Thread(target=lambda: seen.append(i18n.get_lang()))
        t.start()
        t.join()
        seen.append(i18n.get_lang())
        raise RuntimeError
    assert seen == ["zh_TW", "en"] and i18n.get_lang() == "zh_TW"
