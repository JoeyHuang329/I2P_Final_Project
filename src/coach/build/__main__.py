"""uv run python -m coach.build {all|musclemap|mannequin|cues} [--no-cues] [--engine edge|sapi|tone]"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from coach.build import GENERATED_DIR, inputs_hash


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m coach.build")
    ap.add_argument("what", nargs="+", choices=["all", "musclemap", "mannequin", "cues"])
    ap.add_argument("--out", type=Path, default=GENERATED_DIR)
    ap.add_argument("--engine", default="edge", choices=["edge", "sapi", "tone"])
    ap.add_argument("--no-cues", action="store_true", help="all without voice synthesis (offline)")
    ap.add_argument("--debug", action="store_true", help="also write _debug_{front,back}.png with every region coloured")
    a = ap.parse_args(argv)
    what = set(a.what)
    if "all" in what:
        what = {"musclemap", "mannequin"} | (set() if a.no_cues else {"cues"})

    from coach.kb import load_catalog_with_knowledge

    t0 = time.perf_counter()
    cat = load_catalog_with_knowledge()
    rc = 0
    if "musclemap" in what:
        from coach.build import musclemap
        n = musclemap.build(cat, a.out / "muscles", debug=a.debug)
        print(f"[build] musclemap: {len(n)} files -> {a.out / 'muscles'}")
    if "mannequin" in what:
        from coach.build import mannequin
        n = mannequin.build(cat, a.out / "mannequin")
        print(f"[build] mannequin: {len(n)} files -> {a.out / 'mannequin'}")
    if what & {"musclemap", "mannequin"}:
        man = {"inputs_hash": inputs_hash(), "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
               "cards": sorted(cat), "knowledge": {k: v.review_status for k, v in cat.items()}}
        (a.out / "manifest.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    if "cues" in what:
        from coach.build import cues
        rc = cues.build(a.engine)
        print(f"[build] cues: {'ok' if rc == 0 else f'FAILED (exit {rc})'}")
    print(f"[build] done in {time.perf_counter() - t0:.1f}s")
    return rc


if __name__ == "__main__":
    sys.exit(main())
