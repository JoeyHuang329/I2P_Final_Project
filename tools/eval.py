"""MVP evaluation CLI (v1 pack C). Ground truth lives in <COACH_DATA_DIR>/eval/ground_truth.csv.

    uv run python tools/eval.py gt-template --since 2026-11-23    # one blank row per recording
    uv run python tools/eval.py gt-set <session> --attempted 5 --valid 3 --faults "2:PU_SAG;4:PU_SAG"
    uv run python tools/eval.py gt-set <session> --knobs "incline=22"
    uv run python tools/eval.py gt-list
    uv run python tools/eval.py replay <session>                  # current code on one recording
    uv run python tools/eval.py counting | prescription | safety
    uv run python tools/eval.py report [--junit build/junit.xml]  # → docs/mvp/MVP_REPORT.md

<session> is a directory name under <COACH_DATA_DIR>/sessions (or a full path).
Outputs: docs/mvp/eval/{counting,prescription,safety}.{md,json} and docs/mvp/eval/figs/*.png.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main(argv=None) -> int:
    from coach.eval import gt as gtm
    from coach.eval.common import default_gt, find_session, sessions_root

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gt", type=Path, default=None, help="ground_truth.csv (default: data/eval/)")
    ap.add_argument("--sessions", type=Path, default=None, help="recordings root (default: data/sessions)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("gt-template")
    t.add_argument("--since", default="", help="e.g. 2026-11-23 (only recordings from that day on)")
    sub.add_parser("gt-list")
    g = sub.add_parser("gt-set")
    g.add_argument("session")
    g.add_argument("--attempted", type=int)
    g.add_argument("--valid", type=int)
    g.add_argument("--faults")
    g.add_argument("--knobs")
    g.add_argument("--condition")
    g.add_argument("--notes")
    r = sub.add_parser("replay")
    r.add_argument("session")
    r.add_argument("--no-calib", action="store_true")
    r.add_argument("--set", nargs="*", default=[], help="config overrides, e.g. engine.fsm.pushup.bottom_enter=95")
    for name in ("counting", "prescription", "safety"):
        x = sub.add_parser(name)
        x.add_argument("--no-figs", action="store_true")
    rp = sub.add_parser("report")
    rp.add_argument("--junit", type=Path)
    rp.add_argument("--no-figs", action="store_true")
    a = ap.parse_args(argv)
    gt_path = a.gt or default_gt()
    root = a.sessions or sessions_root()

    if a.cmd == "gt-template":
        rows = gtm.template(gt_path, root, since=a.since)
        print(f"[eval] {gt_path}: {len(rows)} rows ({sum(r.has_counts for r in rows)} with counts)")
        print("       open it in Excel / VS Code and fill true_attempted, true_valid, faults, knobs")
    elif a.cmd == "gt-list":
        for x in gtm.load(gt_path):
            print(f"{x.session:48s} {x.card:11s} {x.condition:8s} A/V={x.true_attempted}/{x.true_valid} "
                  f"faults={gtm.fmt_faults(x.faults) or '-'} knobs={gtm.fmt_knobs(x.knobs) or '-'}")
    elif a.cmd == "gt-set":
        d = find_session(a.session, root)
        old = {x.session: x for x in gtm.load(gt_path)}.get(d.name) or gtm.row_from_meta(d)
        if a.attempted is not None:
            old.true_attempted = a.attempted
        if a.valid is not None:
            old.true_valid = a.valid
        if a.faults is not None:
            old.faults = gtm.parse_faults(a.faults)
        if a.knobs is not None:
            old.knobs = gtm.parse_knobs(a.knobs)
        if a.condition is not None:
            old.condition = a.condition
        if a.notes is not None:
            old.notes = a.notes
        gtm.upsert(gt_path, old)
        print(f"[eval] {d.name}: A/V={old.true_attempted}/{old.true_valid} "
              f"faults={gtm.fmt_faults(old.faults) or '-'} knobs={gtm.fmt_knobs(old.knobs) or '-'}")
    elif a.cmd == "replay":
        from coach.eval.replay import live_summary, replay
        d = find_session(a.session, root)
        rp = replay(d, cli=a.set, use_calib=not a.no_calib)
        lv = live_summary(d)
        print(f"live   : {lv.get('reps_valid')}/{lv.get('reps_attempted')} valid/attempted  {lv.get('invalid_reasons')}")
        print(f"replay : {rp.get('reps_valid')}/{rp.get('reps_attempted')} valid/attempted  {rp.get('invalid_reasons')}")
        for p in rp.get("reps") or []:
            print(f"  rep {p['index']:2d} {'VALID  ' if p['valid'] else 'INVALID'} min={p['rom_min']:6.1f}° "
                  f"ecc={p.get('ecc_s', 0):.1f}s {','.join(p['reasons'])}")
        if rp.get("prescription"):
            print("prescription:", json.dumps(rp["prescription"].get("knobs"), ensure_ascii=False))
    elif a.cmd in ("counting", "prescription", "safety"):
        from coach.eval import counting, prescription, safety
        rows = gtm.load(gt_path)
        if a.cmd == "counting":
            res = counting.evaluate(rows, root, figures=not a.no_figs)
        else:
            res = {"prescription": prescription, "safety": safety}[a.cmd].evaluate(rows, root)
        from coach.eval.common import OUT
        print((OUT / f"{a.cmd}.md").read_text(encoding="utf-8"))
        return 0 if res is not None else 1
    elif a.cmd == "report":
        from coach.eval.report import build
        p = build(gt_path, root, junit=a.junit, figures=not a.no_figs)
        print(f"[eval] wrote {p}")
    return 0


def alias(cmd: str, argv: list[str]) -> int:
    """tools/eval_counting.py --gt x.csv --no-figs → main(["--gt", "x.csv", "counting", "--no-figs"])."""
    head, rest, i = [], [], 0
    while i < len(argv):
        if argv[i] in ("--gt", "--sessions") and i + 1 < len(argv):
            head += argv[i:i + 2]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    return main([*head, cmd, *rest])


if __name__ == "__main__":
    sys.exit(main())
