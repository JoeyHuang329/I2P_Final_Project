"""v4 X1：每一下為什麼算／不算。重點：看得到人但姿勢不符，不可以叫 LOST_TRACKING。"""

import json
from dataclasses import replace

import numpy as np
import pytest

from coach import i18n
from coach.app.explain_text import describe, tracking_hint
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import SetSession
from coach.catalog import load_catalog, variation_cli
from coach.core.config import load_config
from coach.engine.detectors import Detection
from coach.engine.explain import NEEDED_JOINTS, UNMEASURED_CODES, explain, from_missing
from coach.engine.fsm import GapLog, RepResult
from coach.engine.hold import HoldFSM
from coach.features.core import (
    FEATURE_REGISTRY,
    POSTURE_CODES,
    FeatureContext,
    Missing,
    compute_all,
)
from coach.geometry.angles import rotate2d
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.perception.tier1.synthetic_backend import SyntheticBackend
from coach.sim.rig import RigParams, render
from coach.source.synthetic import SyntheticSource


# ─────────────── 特徵層：是哪個條件 ───────────────
def leg_ctx(depth=1.0, down_deg=0.0, knee_deg=0.0, vis=None):
    """左腳抬起；down_deg = 放著的右腳抬多高；knee_deg = 抬起的左膝彎多少。"""
    pose = render(RigParams(pose="leg_raise", leg_mode="single", cycle_side="left", depth=depth, yaw_deg=90))
    px, v = pose.kp2d_px().copy(), np.full(len(pose.vis), 0.99)
    leg = [J.knee_right, J.ankle_right]
    hip = px[J.hip_right].copy()
    for sign in (1, -1):                                            # 往天花板（影像上方）轉
        turned = rotate2d(px[leg], sign * down_deg, hip)
        if turned[0, 1] <= hip[1]:
            px[leg] = turned
            break
    px[J.ankle_left] = rotate2d(px[[J.ankle_left]], knee_deg, px[J.knee_left])[0]
    for name, value in (vis or {}).items():
        v[getattr(J, name)] = value
    return FeatureContext(px=px, vis=v, J=J, kp3d=None, gravity_up=None)


def why(ctx, name="leg_raise_single"):
    return compute_all(ctx, [name])[name], ctx.missing.get(name)


def test_good_single_leg_raise_has_a_signal():
    f, m = why(leg_ctx())
    assert f is not None and m is None


def test_resting_leg_raised_30_is_not_lost_tracking():
    f, m = why(leg_ctx(down_deg=30))
    assert f is None and (m.code, m.joint, m.unit) == ("LEG_NOT_DOWN", "hip_right", "deg")
    assert m.measured == pytest.approx(150, abs=4) and m.measured < m.limit == 153


def test_lifted_knee_bent_50_is_not_lost_tracking():
    f, m = why(leg_ctx(knee_deg=50))
    assert f is None and (m.code, m.joint) == ("KNEE_BENT", "knee_left")
    assert m.measured == pytest.approx(130, abs=4) and m.limit == 145


def test_ankle_visibility_049_is_lost_tracking():
    f, m = why(leg_ctx(vis={"ankle_right": 0.49}))
    assert f is None and m == Missing("LOST_TRACKING", "ankle_right", 0.49, 0.5, "visibility")
    # 同時姿勢不符也一樣：看不到的腳不能拿來說姿勢不對
    assert why(leg_ctx(knee_deg=50, vis={"ankle_right": 0.49}))[1].tracking


def test_hands_are_not_needed_for_leg_raises():
    f, _ = why(leg_ctx(vis={"wrist_left": 0.0, "wrist_right": 0.0, "elbow_left": 0.0}))
    assert f is not None


def test_double_and_bent_cards_name_their_condition():
    assert why(leg_ctx(), "leg_raise_double")[1].code == "LEGS_UNEVEN"
    m = why(leg_ctx(depth=0), "leg_raise_bent")[1]
    assert (m.code, m.limit) == ("KNEE_ANGLE_OFF", 155)


def test_trunk_conditions():
    ctx = leg_ctx(depth=0)
    tilted = replace(ctx, px=rotate2d(ctx.px, 40, ctx.px[J.hip_left]), missing={})
    m = why(tilted)[1]
    assert m.code in ("TRUNK_NOT_FLAT", "LEG_BELOW_HIP")
    if m.code == "TRUNK_NOT_FLAT":
        assert m.measured == pytest.approx(40, abs=6) and m.limit == pytest.approx(22.3, abs=.1)


def test_jack_and_burpee_do_not_mix_either():
    pose = render(RigParams(pose="jack", yaw_deg=0))
    px, vis = pose.kp2d_px(), np.full(len(pose.vis), 0.99)
    ctx = FeatureContext(px=rotate2d(px, 40, px[J.hip_left]), vis=vis, J=J, kp3d=None, gravity_up=None)
    m = why(ctx, "jack_standard")[1]
    assert m.code == "TRUNK_NOT_UPRIGHT" and m.measured > m.limit
    side = px.copy()
    side[J.shoulder_right, 0] = side[J.shoulder_left, 0] + 2
    m = why(FeatureContext(px=side, vis=vis, J=J, kp3d=None, gravity_up=None), "jack_standard")[1]
    assert (m.code, m.limit, m.unit) == ("BODY_TOO_SMALL", 5, "px")
    tiny = FeatureContext(px=px * .01, vis=vis, J=J, kp3d=None, gravity_up=None)
    assert why(tiny, "jack_standard")[1].code == why(tiny, "burpee_posture")[1].code == "BODY_TOO_SMALL"
    hidden = vis.copy()
    hidden[J.wrist_left] = .49
    m = why(FeatureContext(px=px, vis=hidden, J=J, kp3d=None, gravity_up=None), "jack_standard")[1]
    assert m.tracking and m.joint == "wrist_left"


def test_fused_signal_blames_the_better_side():
    ctx = leg_ctx(vis={"knee_left": 0.1, "ankle_right": 0.4})
    m = why(ctx, "knee_angle")[1]
    assert m.tracking and m.joint == "ankle_right" and m.measured == pytest.approx(0.4)


# ─────────────── 一段中斷裡混著幾種原因 ───────────────
def test_gap_takes_the_cause_that_lasted_longest():
    bent = [Missing("KNEE_BENT", "knee_left", x, 145, "deg") for x in (120., 130., 140.)]
    g = GapLog()
    g.seen(0.0)
    for i, m in enumerate([Missing(), bent[0], bent[1], bent[2], Missing()]):
        g.add(0.1 * (i + 1), m)
    assert (g.cause().code, g.cause().measured) == ("KNEE_BENT", 130)
    g.seen(1.0)
    for i, m in enumerate([Missing(), Missing(), Missing(), bent[0], bent[1]]):
        g.add(1 + 0.1 * (i + 1), m)
    assert g.cause().tracking


def test_silence_then_a_bad_posture_frame_is_lost_tracking():
    g = GapLog()                                          # 手機斷線 0.6 s，回來第一幀膝蓋是彎的
    g.seen(0.0)
    g.add(0.6, Missing("KNEE_BENT", "knee_left", 120, 145, "deg"))
    assert g.cause().tracking


# ─────────────── 整條管線 ───────────────
def leg_set(edit=None, cli=()):
    """單腿抬腿合成組；edit(t, kp2d, vis) 改每一幀的骨架。回傳 (session, rep 事件)。"""
    cfg = load_config(profile="synthetic", cli=[
        *variation_cli("lr_single"), "source.synthetic.seconds=14", "source.synthetic.noise_px=0",
        "setup.enabled=false", "recording.enabled=false", *cli])
    from coach.catalog import synthetic_overrides
    card = load_catalog()["lr_single"]
    src = SyntheticSource(cfg.source, exercise="leg_raise",
                          variation=synthetic_overrides(card, cfg.source.synthetic))
    pipe, session, reps = Tier1Pipeline(cfg, SyntheticBackend()), SetSession(cfg), []
    for raw in src:
        if edit is not None:
            pose = raw.truth["pose"]
            kp, vis = pose.kp2d.copy(), pose.vis.copy()
            edit(raw.ts, kp, vis, raw.size)
            raw = replace(raw, truth=raw.truth | {"pose": pose.replace(kp2d=kp, vis=vis)})
        reps += [e for e in session.step(pipe.step(raw)).events if e.kind == "rep"]
    return session, reps


def bend_knees(t, kp, vis, size):
    """腿抬到 60° 以上（這一下已經開始）時，抬起的那條腿膝蓋彎 50°。"""
    wh = np.asarray(size, float)
    for s in ("left", "right"):
        hip, knee, ankle = (getattr(J, f"{n}_{s}") for n in ("hip", "knee", "ankle"))
        px = kp[:, :2] * wh
        if hip_angle_raised(px, hip, knee) > 60:
            kp[ankle, :2] = rotate2d(px[[ankle]], 50, px[knee])[0] / wh


def hip_angle_raised(px, hip, knee):
    d = px[knee] - px[hip]
    return np.degrees(np.arctan2(-d[1], abs(d[0]) + 1e-9))


def test_set_with_bent_knees_reports_knee_bent():
    session, reps = leg_set(bend_knees)
    assert reps and session.fsm.reps_valid == 0
    assert set(session.summary().invalid_reasons) == {"KNEE_BENT"}
    d = json.loads(json.dumps(reps[0].as_dict()))                    # 就是 events.jsonl 的一行
    f = d["explain"]["findings"][0]
    assert "cause" not in d["rep"] and d["rep"]["reasons"] == ["KNEE_BENT"]
    assert f["joint"].startswith("knee_") and f["limit"] == 145 and f["measured"] < 145
    assert f["delta"] == pytest.approx(f["measured"] - f["limit"], abs=1e-3)
    assert session.summary().reps[0]["explain"] == reps[0].explain


def test_set_with_hidden_ankle_reports_lost_tracking():
    def hide(t, kp, vis, size):
        wh = np.asarray(size, float)
        px = kp[:, :2] * wh
        if any(hip_angle_raised(px, getattr(J, f"hip_{s}"), getattr(J, f"knee_{s}")) > 60 for s in ("left", "right")):
            vis[J.ankle_left] = .49
    session, reps = leg_set(hide)
    assert set(session.summary().invalid_reasons) == {"LOST_TRACKING"}
    f = reps[0].explain["findings"][0]
    assert (f["joint"], f["limit"], f["unit"]) == ("ankle_left", .5, "visibility")


def run_synthetic(*cli):
    cfg = load_config(profile="synthetic", cli=["source.synthetic.noise_px=0", "recording.enabled=false", *cli])
    pipe, session = Tier1Pipeline(cfg, SyntheticBackend()), SetSession(cfg)
    ticks = [session.step(pipe.step(raw)) for raw in SyntheticSource(cfg.source, exercise=cfg.session.exercise)]
    return cfg, session, ticks


def test_half_squat_delta_matches_the_fsm():
    cfg, session, _ = run_synthetic("session.exercise=squat", "source.synthetic.seconds=14",
                                    "source.synthetic.squat_depths=[1.0,0.45]")
    reps = session.summary().reps
    half = [r for r in reps if r["reasons"] == ["HALF_REP"]]
    good = [r for r in reps if r["valid"]]
    assert half and good
    bottom = cfg.engine.fsm["squat"].bottom_enter
    for r in half:
        f, = r["explain"]["findings"]
        assert (f["code"], f["joint"], f["limit"]) == ("HALF_REP", "knee", bottom)
        assert f["delta"] == pytest.approx(r["rom_min"] - bottom, abs=1e-3) and f["delta"] > 0
    f, = good[0]["explain"]["findings"]
    assert f["code"] == "VALID" and f["delta"] < 0


def test_posture_gate_separates_hidden_joints_from_bad_position():
    cfg, session, ticks = run_synthetic("session.exercise=pushup", "session.view=lateral",
                                        "source.synthetic.seconds=3")
    assert any(t.why is None for t in ticks)

    class Frame:
        pose_raw = type("P", (), {"ok": True})
        missing = {"incline_deg": Missing(joint="shoulder_right", measured=.3, limit=.5, unit="visibility")}
        value = None

        def feature(self, name):
            return self.value

        def why(self, name):
            return self.missing[name]
    st = Frame()
    assert session._gate(st).tracking
    st.value = 80.0
    m = session._gate(st)
    assert (m.code, m.measured, m.limit) == ("OUT_OF_POSITION", 80, cfg.engine.fsm["pushup"].posture_band[1])


def test_plank_break_says_why_the_position_check_failed():
    cfg = load_config().engine.hold["plank"]
    for why_, expected in ((None, "OUT_OF_POSITION"), (Missing(joint="shoulder_right"), "LOST_TRACKING")):
        fsm = HoldFSM(cfg)
        for i in range(60):
            fsm.update(0.0, i / 30)
        for i in range(60, 120):
            fsm.update(0.0, i / 30, False, why_)
        assert [b["reason"] for b in fsm.summary().breaks] == [expected]


# ─────────────── 每一種原因 ───────────────
def rep(*reasons, **kw):
    base = dict(index=1, valid=not reasons, reasons=reasons, t_start=1.0, t_end=3.0, t_min=2.0, rom_min=112.0,
                rom_max=175.0, ecc_s=.2, pause_s=.1, con_s=.1)
    return RepResult(**(base | kw))


def cfg_of(exercise):
    return load_config().engine.fsm[exercise]


@pytest.mark.parametrize("reason,measured,limit", [
    ("HALF_REP", 112.0, "bottom_enter"), ("BOUNCING", .2, "min_ecc_s"), ("TOO_FAST", .1, "min_con_s"),
    ("TIMEOUT", 2.0, "max_rep_s")])
def test_fsm_reasons(reason, measured, limit):
    c = cfg_of("squat")
    f, = explain(rep(reason), c).findings
    assert f.measured == pytest.approx(measured) and f.limit == getattr(c, limit)
    assert f.delta == pytest.approx(measured - f.limit)


def test_detector_reason_uses_the_detection_inside_the_rep():
    det = Detection("SQ_VALGUS", "L1", .31, .25, .2, .8, "full", 1.4, 1.5, 0.0)
    f, = explain(rep("SQ_VALGUS"), cfg_of("squat"), [replace(det, t_confirm=.5, value=.9), det]).findings
    assert (f.measured, f.limit, f.t, f.joint) == (.31, .25, 1.5, "knees")


def test_tracking_reason_keeps_the_subject_lock_status():
    f, = explain(rep("LOST_TRACKING", cause=Missing(status="ambiguous")), cfg_of("squat")).findings
    assert f.status == "ambiguous" and f.text_key == "explain.LOST_TRACKING.nobody"


@pytest.mark.parametrize("stage,missing", [("BURPEE_CROUCH", "plank"), ("BURPEE_PLANK", "pushup"),
                                           ("BURPEE_STAND", "jump")])
def test_burpee_names_the_missing_stage(stage, missing):
    f, = explain(rep("HALF_REP", stage=stage), cfg_of("burpee")).findings
    assert f.text_key == f"explain.HALF_REP.{missing}"


# ─────────────── 文字 ───────────────
@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_every_finding_has_text(lang):
    i18n.set_lang(lang)
    try:
        strings = i18n.strings(lang)
        found = [from_missing(Missing(c, "knee_left", 120.0, 145.0, "deg")) for c in POSTURE_CODES]
        found += [from_missing(Missing()), from_missing(Missing(joint="ankle_left", measured=.4, limit=.5))]
        for ex in ("squat", "pushup", "leg_raise", "jack", "burpee"):
            c = cfg_of(ex)
            for r in (rep(), rep("HALF_REP"), rep("BOUNCING"), rep("TOO_FAST"), rep("TIMEOUT"),
                      *(rep("HALF_REP", stage=s) for s in ("BURPEE_CROUCH", "BURPEE_PLANK", "BURPEE_STAND"))):
                found += explain(r, c).findings
        det = Detection("PU_SAG", "L0", 14., 10., .4, .8, "full", 1.4, 1.5, 0.0)
        for code in ("PU_SAG", "PL_SAG", "SQ_VALGUS"):
            found += explain(rep(code), cfg_of("squat"), [replace(det, code=code)]).findings
            found += explain(rep(code), cfg_of("squat")).findings          # 沒有偵測紀錄（舊資料）
        for f in found:
            assert f.text_key in strings, f.text_key
            text = describe(f)
            assert "{" not in text and not text.startswith(("explain.", "reason.")), text
        for code in POSTURE_CODES:
            assert f"reason.{code}" in strings
    finally:
        i18n.set_lang("zh_TW")


def test_needed_joints_match_what_the_code_measures():
    engine = load_config().engine
    for ex, joints in NEEDED_JOINTS.items():
        c = engine.fsm.get(ex) or engine.hold[ex]
        needs = set(FEATURE_REGISTRY[c.signal].needs)
        if c.posture_feature:
            needs |= set(FEATURE_REGISTRY[c.posture_feature].needs)
        assert set(joints) == needs, ex


def test_hint_names_only_the_joints_of_the_exercise():
    i18n.set_lang("zh_TW")
    assert "手" not in tracking_hint("leg_raise") and "手腕" in tracking_hint("jack")


def test_live_hint_says_posture_not_framing():
    from coach.app.engine_service import _tick_to_web
    session, _ = leg_set()
    tick = type("T", (), dict(in_position=True, tracking_status="", setup=None, signal=None))()
    i18n.set_lang("zh_TW")
    tick.why = Missing("KNEE_BENT", "knee_left", 130.0, 145.0, "deg")
    assert "左膝沒有打直" in _tick_to_web(session, tick, 30)["exercise_tracking_hint"]
    tick.why = Missing(joint="ankle_left", measured=.4, limit=.5, unit="visibility")
    assert _tick_to_web(session, tick, 30)["exercise_tracking_hint"] == tracking_hint("leg_raise")
    tick.why = None
    assert _tick_to_web(session, tick, 30)["exercise_tracking_hint"] == ""


# ─────────────── 賽後分析、課表 ───────────────
def test_analysis_uses_the_new_codes():
    from coach.web import coach_analysis as ca
    assert set(POSTURE_CODES) <= ca.CODES
    for lang in i18n.LANGS:
        assert {f"coach.{k}.{c}" for k in ("label", "tip") for c in ca.CODES | ca.KNOBS} <= set(i18n.strings(lang))
    i18n.set_lang("en")
    m = Missing("KNEE_BENT", "knee_left", 134.0, 145.0, "deg")
    r = rep("KNEE_BENT", cause=m)
    c = cfg_of("leg_raise")
    s = dict(exercise="leg_raise", source="camera", reps_valid=0, reps_attempted=2,
             reps=[r.as_dict() | {"explain": explain(r, c).as_dict()}],
             invalid_reasons={"KNEE_BENT": 1, "LOST_TRACKING": 1})
    _, options = ca.report(s, [])
    lost, bent = (next(o for o in options if o["evidence"].startswith(x)) for x in ("Tracking lost", "Knee not"))
    assert "134°, limit 145°" in bent["evidence"] and "frame" not in bent["action"]
    assert "ankles" in lost["action"] and "hand" not in lost["action"] and "wrist" not in lost["action"]
    i18n.set_lang("zh_TW")


def test_unmeasured_reps_do_not_make_the_plan_easier(monkeypatch):
    from coach.web import workout_plan as wp
    for code in sorted(UNMEASURED_CODES) + ["HALF_REP"]:
        s = dict(source="camera", exercise="leg_raise", variation="lr_single", reps_valid=1, reps_attempted=5,
                 invalid_reasons={code: 4})
        monkeypatch.setattr(wp.ca, "load", lambda svc, sid, s=s: (s, []))
        got = wp._selected_workout(None, "x", load_catalog())
        assert got["flags"] and got["lower_acceptance"] == (code == "HALF_REP"), code
