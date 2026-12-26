"""uv run python -m coach.kb {validate|diff|schema} ..."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m coach.kb")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="hard failures exit 1; warnings are printed")
    v.add_argument("paths", nargs="+", type=Path)
    d = sub.add_parser("diff", help="compare a pack with vanilla and list conflicts")
    d.add_argument("path", type=Path)
    s = sub.add_parser("schema", help="print the JSON Schema of a pack")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "schema":
        from coach.kb.schema import json_schema
        print(json.dumps(json_schema(), indent=2, ensure_ascii=False))
        return 0
    if a.cmd == "validate":
        from coach.kb.validate import validate_file
        bad = 0
        for p in a.paths:
            r = validate_file(p)
            print(r.text())
            bad += not r.ok
        return 1 if bad else 0
    from coach.kb.merge import merge_packs
    from coach.kb.schema import PACKS_DIR, load_pack
    van = load_pack(PACKS_DIR / "vanilla_v0.yaml")
    other = load_pack(a.path)
    vv = {x.id: x for x in van.variations}
    print(f"# diff {other.pack.id} vs {van.pack.id}\n")
    print("| variation | status | muscle | vanilla | this pack |")
    print("|---|---|---|---|---|")
    for x in other.variations:
        base = vv.get(x.id)
        bm = {m.id: f"{m.role}/{m.basis}" for m in (base.muscles if base else [])}
        om = {m.id: f"{m.role}/{m.basis}" for m in x.muscles}
        for mid in sorted(set(bm) | set(om)):
            if bm.get(mid) != om.get(mid):
                print(f"| {x.id} | {x.review.status} | {mid} | {bm.get(mid, '—')} | {om.get(mid, '—')} |")
    missing = sorted(set(vv) - {x.id for x in other.variations})
    print(f"\nnot covered by this pack: {', '.join(missing) or '—'}")
    rep = merge_packs([van, other])
    print(f"conflicts (card shown as pending): {json.dumps(rep.conflicts, ensure_ascii=False) or '—'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
