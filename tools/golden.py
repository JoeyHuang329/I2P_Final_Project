"""黃金錄檔（T2.8 → W3）：把「正確答案確定」的錄檔放進 repo，之後每次改程式都自動重播比對。

    uv run python tools/golden.py add "$env:COACH_DATA_DIR\\sessions\\<目錄>" --name s01_squat_lateral_7of10 `
        --expect-valid 7 --expect-attempted 10 --note "FFHFFHFFHF, 自己數過"
    uv run python tools/golden.py add <棒式目錄> --name s01_plank_breaks2 --expect-breaks 2
    uv run python tools/golden.py list
    uv run python tools/golden.py check                # 全部重播；任何一段不符 → 非零結束碼
    uv run python -m pytest tests/test_golden.py       # CI 也會跑同一件事

放進 repo 的只有骨架數字（tier1.npz）與精簡過的 meta.json，**沒有影片、沒有影像**。
預期值必須是「您數過的真實次數」，不是系統當時算出來的數字——否則回歸測試只會保護錯誤。
（--from-summary 只在您已經確認系統當時數對時才用。）
只放您自己的錄檔；同學的錄檔在同意書涵蓋之前不要放進 repo（runbook_w2 T2.9）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from coach.core.paths import REPO_ROOT
from coach.recording.session_io import load_session

GOLDEN = REPO_ROOT / "tests" / "data" / "golden"
KEEP_META = ("schema_ver", "status", "recorded_at", "app_version", "session", "source", "lang",
             "summary", "perception_caps")


def add(src: Path, name: str, expect: dict, note: str, root: Path = GOLDEN, force: bool = False) -> Path:
    s = load_session(src)
    if s.meta.get("status") != "complete":
        raise SystemExit(f"{src}: status={s.meta.get('status')} (incomplete recording)")
    dst = root / name
    if dst.exists() and not force:
        raise SystemExit(f"{dst} exists (use --force)")
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "tier1.npz", dst / "tier1.npz")
    meta = {k: s.meta[k] for k in KEEP_META if k in s.meta}
    if isinstance(meta.get("summary"), dict):
        meta["summary"] = {k: v for k, v in meta["summary"].items() if k != "reps"}
    (dst / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    sess = s.meta.get("session", {})
    exp = {"exercise": sess.get("exercise"), "view": sess.get("view", "lateral"),
           "source": (s.meta.get("source") or {}).get("name", "?"), "note": note, **expect}
    if sess.get("variation"):               # v1 包 C：沒有存卡片的話，重播時 K1–K4、卡片閾值都不會套用
        exp["variation"] = sess["variation"]
    if sess.get("slow_eccentric"):
        exp["slow_eccentric"] = True
    (dst / "expected.json").write_text(json.dumps(exp, ensure_ascii=False, indent=2), encoding="utf-8")
    size = (dst / "tier1.npz").stat().st_size / 1e6
    rel = dst.relative_to(REPO_ROOT) if dst.is_relative_to(REPO_ROOT) else dst
    print(f"[golden] {rel}  ({size:.2f} MB)  expect {expect}")
    if size > 3:
        print("  ⚠ > 3 MB: consider a shorter clip (golden sessions are committed to Git)")
    return dst


def replay(golden_dir: Path) -> dict:
    from coach.app.live import run
    from coach.core.config import load_config

    exp = json.loads((golden_dir / "expected.json").read_text(encoding="utf-8"))
    cli = [f"source.replay.session={golden_dir}", f"session.exercise={exp['exercise']}",
           f"session.view={exp.get('view', 'lateral')}"]
    if exp.get("variation"):
        cli.append(f"session.variation={exp['variation']}")
    if exp.get("slow_eccentric"):
        cli.append("session.slow_eccentric=true")
    cli += exp.get("cli", [])
    return run(load_config(profile="replay", cli=cli), headless=True).session


def compare(exp: dict, got: dict) -> list[str]:
    bad = []
    for k in ("reps_valid", "reps_attempted"):
        if k in exp and got.get(k) != exp[k]:
            bad.append(f"{k}: expected {exp[k]}, got {got.get(k)}")
    h = got.get("hold") or {}
    if "breaks" in exp and h.get("n_breaks") != exp["breaks"]:
        bad.append(f"breaks: expected {exp['breaks']}, got {h.get('n_breaks')}")
    if "effective_s" in exp and abs(h.get("effective_s", -1) - exp["effective_s"]) > exp.get("tol_s", 1.0):
        bad.append(f"effective_s: expected {exp['effective_s']}±{exp.get('tol_s', 1.0)}, "
                   f"got {h.get('effective_s')}")
    return bad


def dirs(root: Path = GOLDEN) -> list[Path]:
    return sorted(p for p in root.glob("*") if (p / "expected.json").exists())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_add = sub.add_parser("add")
    a_add.add_argument("session", type=Path)
    a_add.add_argument("--name", required=True)
    a_add.add_argument("--expect-valid", type=int)
    a_add.add_argument("--expect-attempted", type=int)
    a_add.add_argument("--expect-breaks", type=int)
    a_add.add_argument("--expect-effective", type=float)
    a_add.add_argument("--tol", type=float, default=1.0, help="effective_s tolerance (s)")
    a_add.add_argument("--from-summary", action="store_true")
    a_add.add_argument("--note", default="")
    a_add.add_argument("--force", action="store_true")
    sub.add_parser("list")
    a_chk = sub.add_parser("check")
    a_chk.add_argument("--name")
    a = ap.parse_args(argv)

    if a.cmd == "add":
        exp: dict = {}
        if a.from_summary:
            sm = load_session(a.session).meta.get("summary") or {}
            if sm.get("hold"):
                exp |= {"breaks": sm["hold"]["n_breaks"], "effective_s": sm["hold"]["effective_s"]}
            else:
                exp |= {"reps_valid": sm.get("reps_valid"), "reps_attempted": sm.get("reps_attempted", 0) + bool(sm.get("trailing"))}   # replay still sees it
        for k, v in (("reps_valid", a.expect_valid), ("reps_attempted", a.expect_attempted),
                     ("breaks", a.expect_breaks), ("effective_s", a.expect_effective)):
            if v is not None:
                exp[k] = v
        if "effective_s" in exp:
            exp["tol_s"] = a.tol
        if not exp:
            ap.error("give --expect-valid/--expect-attempted (reps) or --expect-breaks (plank)")
        add(a.session, a.name, exp, a.note, force=a.force)
        return 0
    if a.cmd == "list":
        for d in dirs():
            print(f"  {d.name:40s} {json.loads((d / 'expected.json').read_text(encoding='utf-8'))}")
        return 0
    rc = 0
    for d in dirs():
        if a.name and d.name != a.name:
            continue
        exp = json.loads((d / "expected.json").read_text(encoding="utf-8"))
        bad = compare(exp, replay(d))
        print(f"{'OK  ' if not bad else 'FAIL'} {d.name}  {'; '.join(bad)}")
        rc |= int(bool(bad))
    return rc


if __name__ == "__main__":
    sys.exit(main())
