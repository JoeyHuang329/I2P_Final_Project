"""v4 C1：解說卡。一次一個原因、來源時間計時、文字不鏡像、沒有影像也能畫。"""

import queue

import numpy as np
import pytest

from coach import i18n
from coach.app import explain_text, overlay
from coach.app.engine_service import EngineService, _event_to_web
from coach.app.explain_text import card, describe, edges_for, shown_card
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.core.config import load_config
from coach.engine.explain import explain, primary
from coach.engine.fsm import FsmEvent, RepResult
from coach.features.core import POSTURE_CODES, Missing
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.perception.tier1.synthetic_backend import SyntheticBackend
from coach.source.synthetic import SyntheticSource


@pytest.fixture(autouse=True)
def zh():
    i18n.set_lang("zh_TW")
    yield
    i18n.set_lang("zh_TW")


def explained(*reasons, exercise="squat", **kw):
    base = dict(index=4, valid=not reasons, reasons=reasons, t_start=1.0, t_end=3.0, t_min=2.0, rom_min=112.0,
                rom_max=175.0, ecc_s=.2, pause_s=.1, con_s=.1)
    return explain(RepResult(**(base | kw)), load_config().engine.fsm[exercise]).as_dict()


# ─────────────── 卡片內容 ───────────────
def test_half_rep_card():
    c = card(explained("HALF_REP"))
    limit = load_config().engine.fsm["squat"].bottom_enter
    assert (c["title"], c["big"], c["number"]) == ("第 4 下不算", "112°", True)
    assert c["label"] == "這一下最低 112°" and f"{limit:.0f}°" in c["text"]
    assert c["progress"] == pytest.approx((175 - 112) / (175 - limit), abs=1e-3)
    i18n.set_lang("en")
    assert card(explained("HALF_REP"))["title"] == "Rep 4 not counted"


@pytest.mark.parametrize("code", POSTURE_CODES)
def test_every_posture_reason_has_a_card(code):
    c = card(explained(code, exercise="leg_raise", cause=Missing(code, "knee_left", 123.6, 145.0, "deg")))
    assert c["big"] == "124°" and c["number"] and c["text"] and c["progress"] is None
    if code != "NOT_LIFTED":                         # 棒式的肩膀高度是比例，不是角度：文字只說怎麼做，不寫數字
        assert "124" in c["text"]


def test_lost_tracking_names_the_joint_and_never_a_number():
    e = explained("LOST_TRACKING", exercise="leg_raise",
                  cause=Missing(joint="ankle_left", measured=.31, limit=.5, unit="visibility"))
    c = card(e)
    assert c["big"] == "左腳踝" and not c["number"] and c["progress"] is None
    assert not any(ch.isdigit() for ch in c["big"] + c["text"] + c["label"])
    status = card(explained("LOST_TRACKING", cause=Missing(status="ambiguous")))
    assert status["text"] == i18n.t("tracking.ambiguous")
    r = RepResult(1, False, ("LOST_TRACKING",), 0, 1, .5, 155., 175., .5, 0, .5)
    assert _event_to_web(FsmEvent("rep", 1.0, rep=r))["rom"] is None


def test_only_the_main_reason():
    assert primary([]) is None
    pick = lambda *codes: primary([{"code": c} for c in codes])["code"]          # noqa: E731
    assert pick("BOUNCING", "TOO_FAST", "SQ_VALGUS") == "SQ_VALGUS"
    assert pick("HALF_REP", "PU_SAG") == "PU_SAG"
    assert pick("SQ_VALGUS", "KNEE_BENT") == "KNEE_BENT"
    assert pick("TOO_FAST", "BOUNCING") == "BOUNCING"


def test_words_when_the_number_means_nothing_to_the_user():
    burpee = card(explained("HALF_REP", exercise="burpee", stage="BURPEE_STAND"))
    assert burpee["big"] == "少了最後的跳躍" and burpee["text"] == "" and not burpee["number"]
    jack = card(explained("HALF_REP", exercise="jack"))
    assert not jack["number"] and jack["progress"] is not None


def test_valid_rep_shows_only_the_margin():
    limit = load_config().engine.fsm["squat"].bottom_enter
    c = card(explained(rom_min=limit - 6))
    assert c == {"index": 4, "valid": True, "text": "✓ 餘裕 6°"}
    assert card(explained(exercise="jack")) is None and card(explained(exercise="burpee")) is None


def test_rounding_never_contradicts_the_decision():
    limit = load_config().engine.fsm["squat"].bottom_enter
    f = explained("HALF_REP", rom_min=limit + .3)["findings"][0]
    assert f"{limit + .3:.1f}°" in describe(f)


def test_edges_follow_the_side():
    both, left = edges_for("knee", "mediapipe33"), edges_for("knee_left", "mediapipe33")
    assert set(left) == {(J.hip_left, J.knee_left), (J.knee_left, J.ankle_left)}
    assert set(left) < set(both) and len(both) == 4
    assert edges_for(None, "mediapipe33") == []
    for j in (*explain_text.CHAINS, "shoulder_right"):
        assert edges_for(j, "mediapipe33"), j


# ─────────────── 何時出現、何時收掉 ───────────────
def squat_run(*cli, seconds=14):
    cfg = load_config(profile="synthetic", cli=[
        "session.exercise=squat", f"source.synthetic.seconds={seconds}", "source.synthetic.noise_px=0",
        "source.synthetic.squat_depths=[1.0,0.45,1.0]", "recording.enabled=false", *cli])
    pipe, session = Tier1Pipeline(cfg, SyntheticBackend()), SetSession(cfg)
    for raw in SyntheticSource(cfg.source, exercise="squat"):
        st = pipe.step(raw)
        yield st, session, session.step(st)


def test_card_lifetime_uses_source_time_and_the_next_rep_clears_it():
    shown, closed, started = [], None, None
    for st, session, tick in squat_run():
        for e in tick.events:
            if e.kind == "rep" and e.rep.index == 2:
                closed = st.raw.ts
            if e.kind == "phase" and e.phase_to == "DESCEND" and closed and started is None:
                started = st.raw.ts
        c = shown_card(session)
        if c and c["index"] == 2:
            shown.append((st.raw.ts, bool(c["edges"])))
    assert shown[0][0] == closed
    assert started is not None and shown[-1][0] < started and shown[-1][0] <= closed + 4.0
    assert all(red == (t - closed <= 2.0) for t, red in shown)


def test_card_expires_without_a_next_rep():
    # 最後一下之後一直站著：4 秒收掉、關節 2 秒就不紅
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat"])
    s = SetSession(cfg)
    s._shown, s._t_last = (10.0, explained("HALF_REP")), 12.0
    assert shown_card(s)["edges"]
    s._t_last = 12.1
    assert shown_card(s)["edges"] == []
    s._t_last = 14.1
    assert shown_card(s) is None


def test_flag_and_margin_switch():
    e = explained(rom_min=60)
    for cli, valid, invalid in (([], True, True), (["ui.explain_margin=false"], False, True),
                                (["features.live_explain=false"], False, False)):
        s = SetSession(load_config(profile="synthetic", cli=["session.exercise=squat", *cli]))
        s._t_last = 1.0
        for ex, want in ((e, valid), (explained("HALF_REP"), invalid)):
            s._shown = (0.0, ex)
            assert (shown_card(s) is not None) == want, cli


# ─────────────── 疊圖 ───────────────
@pytest.mark.parametrize("font", [True, False])
def test_overlay_red_joints_text_not_mirrored_and_no_image_needed(monkeypatch, font):
    """兩種機器都驗：有中文字型畫中文；沒有的（GitHub 的 Ubuntu）畫英文，畫面以外仍是中文。"""
    from dataclasses import replace

    from coach.app import text

    monkeypatch.setattr(text, "cjk_available", lambda: font)
    monkeypatch.setattr(overlay, "cjk_available", lambda: font)
    monkeypatch.setattr(overlay, "text_width", lambda s, *a: 20 * len(s))
    texts = []
    monkeypatch.setattr(overlay, "put_text", lambda img, text, org, *a, **k: texts.append((text, org)))
    st, session, c = next((st, session, shown_card(session)) for st, session, _ in squat_run()
                          if (shown_card(session) or {}).get("valid") is False)
    red = {}
    for mirror in (False, True):
        for raw in (st.raw, replace(st.raw, bgr=None, pose=st.pose_raw)):                       # 手機鏡頭沒有影像
            s2 = replace(st, raw=raw)
            img = overlay.base_image(s2, mirror)
            before = img.copy()
            overlay.draw_explanation(img, s2, session, mirror)
            mask = (np.abs(img.astype(int) - overlay.RED).sum(axis=2) < 30) & (img != before).any(axis=2)
            red[mirror, raw.bgr is None] = np.nonzero(mask)[1].mean()
    assert "最低" in c["label"]
    if font:
        assert {t for t, _ in texts} == {c["label"]}
    else:
        with i18n.using("en"):
            assert {t for t, _ in texts} == {shown_card(session)["label"].replace("°", " deg")}
    w = st.raw.size[0]
    assert red[True, True] == pytest.approx(w - 1 - red[False, True], abs=3)   # 骨架鏡像，文字照常


def test_overlay_without_a_person_or_after_two_seconds(monkeypatch):
    cfg = load_config(profile="synthetic", cli=["session.exercise=squat", "source.synthetic.seconds=1"])
    pipe, s = Tier1Pipeline(cfg, SyntheticBackend()), SetSession(cfg)
    st = pipe.step(next(iter(SyntheticSource(cfg.source, exercise="squat"))))
    from coach.perception.types import PoseFrame
    empty = PoseFrame.empty(0.0, J.n_joints, "mediapipe33", st.raw.size, 0, "synthetic")
    st.pose_raw = st.pose = empty
    s._shown, s._t_last = (0.0, explained("LOST_TRACKING", cause=Missing(joint="ankle_left"))), .5
    img = overlay.base_image(st, True)
    clean = img.copy()
    overlay.draw_explanation(img, st, s, True)
    assert (img != clean).any()                                               # 沒有人也看得到文字
    s._t_last, img = 2.5, clean.copy()
    overlay.draw_explanation(img, st, s, True)
    assert (img == clean).all()


# ─────────────── 端到端 ───────────────
@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_events_carry_the_card(tmp_path, monkeypatch, lang):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", realtime=False, audio=False,
                        cli=["web.synthetic_seconds=16", "source.synthetic.squat_depths=[1.0,0.45,1.0]"])
    q = svc.subscribe()
    svc.start("sq_std", lang=lang, source="synthetic", extra_cli=["session.side_only_squat=true"])
    svc.wait(60)
    ev = []
    while True:
        try:
            ev.append(q.get_nowait())
        except queue.Empty:
            break
    reps = [e for e in ev if e["type"] == "rep"]
    bad = next(e for e in reps if not e["valid"])
    cards = [e["card"] for e in ev if e["type"] == "tick" and e.get("card")]
    mine = [c for c in cards if c["index"] == bad["index"]]
    assert mine and mine[0]["big"] == f"{bad['rom']:.0f}°" and mine[0]["edges"]
    assert ("Rep" in mine[0]["title"]) == (lang == "en")
    # 計數事件之後馬上就有卡，不等下一次 5 Hz 的 tick
    i = ev.index(bad)
    assert next(e for e in ev[i:] if e["type"] == "tick")["card"]["index"] == bad["index"]
