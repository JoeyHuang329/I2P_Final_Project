"""改碼演練的證明（docs/CHANGE_DRILLS.md）：用真正的程式與目前的設定跑一次，印出改了之後會變的數字。

    uv run python tools/drill_proof.py                # 列出題目
    uv run python tools/drill_proof.py squat          # 改之前、改之後各跑一次
    uv run python tools/drill_proof.py squat --set engine.fsm.squat.bottom_enter=80 --set engine.fsm.squat.bottom_exit=90

不需要攝影機、聲音與網路；計數用合成來源。這裡沒有任何門檻：數字全部來自設定檔、內容檔與 src/。
"""

from __future__ import annotations

import argparse
import contextlib
import io
import sys

import numpy as np

from coach import i18n
from coach.core.config import load_config


def run_card(card: str, cli: list[str], extra: list[str]):
    from coach.app.live import run
    from coach.catalog import variation_cli
    cfg = load_config(profile="synthetic", cli=[*variation_cli(card), "recording.enabled=false", "session.side_only_squat=true", *extra, *cli])
    with contextlib.redirect_stdout(io.StringIO()):          # the full JSON summary is not needed here
        return cfg, run(cfg, headless=True).session


def squat(cli):
    cfg, s = run_card("sq_std", cli, ["source.synthetic.seconds=18", "source.synthetic.squat_depths=[1.0,0.85,0.8,0.7,0.6]"])
    print(f"bottom_enter = {cfg.engine.fsm['squat'].bottom_enter:g} deg")
    for r in s["reps"]:
        print(f"  rep {r['index']}: lowest knee angle {r['rom_min']:5.1f} deg  ->  {'VALID' if r['valid'] else 'not counted: ' + ', '.join(r['reasons'])}")
    print(f"counted {s['reps_valid']} of {s['reps_attempted']}")


def sag(cli):
    for deg in (6, 7, 10, 12, 15):
        cfg, s = run_card("pl_std", cli, ["source.synthetic.seconds=9", f"source.synthetic.sag_events=[[5,2,{deg}]]"])
        print(f"hips sag {deg:2d} deg  ->  {'warning' if s['detections'].get('PL_SAG') else 'silent'}")
    print(f"PL_SAG max_deg = {cfg.engine.detectors['PL_SAG'].thresholds['max_deg']:g} deg, confirm_ms = {cfg.engine.detectors['PL_SAG'].confirm_ms:g}")


def boss(cli):
    from coach.app.battle import MAX_LEVEL, Battle
    cfg = load_config(cli=cli)
    print("Boss HP by level:", [Battle(level=n, hp_base=cfg.battle.hp_base, hp_per_level=cfg.battle.hp_per_level).max_hp for n in range(1, MAX_LEVEL + 1)])


def menu(cli):
    from coach.kb import load_catalog_with_knowledge
    from coach.web.workout_plan import PlanRequest, _layout, _selection, plannable
    cfg, cat = load_config(cli=cli), load_catalog_with_knowledge()
    ok = plannable(cat, cfg.web.plan_exclude)
    print(f"{len(ok)} of {len(cat)} cards may be put into a plan; kept out: {', '.join(cfg.web.plan_exclude)}")
    req = PlanRequest(level="regular", days=3, use_ai=False)
    for day, (ids, _) in zip("123", _selection(req, _layout(req, ok), False)[1], strict=True):
        print(f"  day {day}: {', '.join(ids)}")


def card(cli):
    from coach.app.live import build
    from coach.app.pipeline import Tier1Pipeline
    from coach.app.session import SetSession
    from coach.catalog import variation_cli
    from coach.source.base import RawFrame
    cfg = load_config(profile="synthetic", cli=[*variation_cli("sq_std"), "recording.enabled=false", "session.side_only_squat=true",
                                                "source.synthetic.squat_depths=[1.0,0.5]", "source.synthetic.seconds=13", *cli])
    source, backend, _ = build(cfg, realtime_synthetic=False)
    pipe, session = Tier1Pipeline(cfg, backend), SetSession(cfg)
    for raw in source:
        session.step(pipe.step(raw), None)
        if session.shown_explanation() is not None:
            break
    start = t = raw.ts                                       # the person now stands still: only the time limit can remove the card
    while session.shown_explanation() is not None:
        t += 1 / 30
        session.step(pipe.step(RawFrame(ts=t, bgr=raw.bgr, frame_idx=0, truth={"pose": raw.truth["pose"].replace(ts=t)})), None)
    print(f"explain_card_s = {cfg.ui.explain_card_s:g}; the card of the first invalid rep was on screen for {t - start:.1f} s")


def words(cli, text=None):
    from coach.app.goal_chat import hear, taxonomy
    for region, r in taxonomy().regions.items():
        if r.clarify:
            print(f"{region}: {r.clarify.question.en}")
            for o in r.clarify.options:
                print(f"    [{o.zh_TW} | {o.en}]  ->  {', '.join(o.muscles)}")
    if text:
        print(f"heard {text!r}: {hear(text).model_dump(exclude_defaults=True)}")


def relock(cli):
    from coach.perception.tier1.subject_lock import Subject, SubjectLock
    cfg = load_config(cli=cli)
    lock, hist = SubjectLock(cfg.perception.tier1.relock_after_s), np.eye(64)[0]
    lock.allow_relock = True
    standing, lying = Subject(np.array([100.0, 200.0]), 70, hist), Subject(np.array([500.0, 420.0]), 70, hist)
    for i in range(5):
        lock.choose([standing], i / 30)
    for i in range(5, 900):
        if lock.choose([lying], i / 30) is not None:
            print(f"relock_after_s = {cfg.perception.tier1.relock_after_s:g}; the person who moved was followed again after {(i - 4) / 30:.1f} s")
            return
    print(f"relock_after_s = {cfg.perception.tier1.relock_after_s:g}; the person who moved was not followed again within 30 s")


def cue(cli, name="cue_sq_shallow"):
    from coach.audio.bank import cache_dir, verify
    from coach.core.paths import resolve_dir
    cfg = load_config(cli=cli)
    for lang in i18n.LANGS:
        rep = verify(cache_dir(resolve_dir(cfg.paths.data_dir, "COACH_DATA_DIR"), cfg.audio, lang), lang)
        state = next((k for k in ("ok", "missing", "stale", "corrupt") if name in getattr(rep, k)), "not a reflex cue")
        print(f"{lang}: {i18n.cue_text(name, lang)!r}  recorded voice: {state}")


def dose(cli):
    from coach.engine.standards import default_dose
    for level in ("beginner", "regular"):
        print(level, {ex: default_dose(ex, level) for ex in ("squat", "pushup", "plank", "leg_raise", "jack", "burpee")})


def light(cli):
    from coach.app.pipeline import Tier1Pipeline
    from coach.core.registry import POSE_BACKENDS
    from coach.engine.setup_check import SetupValidator
    from coach.plugins import load_all
    from coach.sim.rig import RigParams, render
    from coach.source.base import RawFrame
    load_all()
    cfg = load_config(profile="synthetic", cli=cli)
    out = []
    for luma in (30, 40, 50, 60, 70, 90):
        pipe, v = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1)), SetupValidator(cfg.setup, "squat", "lateral", cfg.filtering.min_visibility, 1)
        p = RigParams(yaw_deg=90)
        img = np.full((p.image_wh[1], p.image_wh[0], 3), luma, np.uint8)
        for i in range(45):
            rep = v.step(pipe.step(RawFrame(ts=i / 30, bgr=img, frame_idx=i, truth={"pose": render(p, t=i / 30, frame_idx=i)})), None)
        out.append(f"{luma}: {next(c.status for c in rep.checks if c.name == 'lighting')}")
    print(f"min_luma = {cfg.setup.min_luma:g}; brightness of the person -> {', '.join(out)}")


TOPICS = {"squat": squat, "sag": sag, "boss": boss, "menu": menu, "card": card, "words": words, "relock": relock, "cue": cue, "dose": dose, "light": light}


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("topic", nargs="?", choices=sorted(TOPICS))
    ap.add_argument("text", nargs="?", help="words: a sentence to test; cue: a cue id")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    a = ap.parse_args(argv)
    if a.topic is None:
        print("topics:", ", ".join(sorted(TOPICS)))
        return 0
    if a.text and a.topic in ("words", "cue"):
        TOPICS[a.topic](a.set, a.text)
    else:
        TOPICS[a.topic](a.set)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
