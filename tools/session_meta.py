"""查看／補寫錄檔的 meta.json（T2.5）。

    uv run python tools/session_meta.py list                       # 列出所有錄檔與關鍵欄位
    uv run python tools/session_meta.py show <目錄>
    uv run python tools/session_meta.py set <目錄> --rir 2 --decline n --note "left knee felt off"
    uv run python tools/session_meta.py set <目錄> --condition half   # 錄錯標籤時更正

誠實原則：事後補寫的 RIR 會被標記 rir_entered_late=true 與補寫時間。
自評 RIR 的價值在於「當下」，隔天補的數字在分析時要能被排除或分開看（待查證清單 §3.1）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from coach.core.paths import resolve_dir
from coach.recording.recorder import write_json_atomic


def _sessions_root() -> Path:
    return resolve_dir("data", "COACH_DATA_DIR") / "sessions"


def cmd_list() -> int:
    root = _sessions_root()
    rows = sorted(root.glob("*/meta.json"))
    if not rows:
        print(f"(no sessions under {root})")
        return 0
    print(f"{'session':44s} {'status':9s} {'cond':8s} {'reps':7s} {'rir':4s} decline")
    for m in rows:
        d = json.loads(m.read_text(encoding="utf-8"))
        s = d.get("summary") or {}
        reps = f"{s.get('reps_valid', '?')}/{s.get('reps_attempted', '?')}"
        print(f"{m.parent.name:44s} {d.get('status', '?'):9s} "
              f"{d.get('session', {}).get('condition', '?'):8s} {reps:7s} "
              f"{str(d.get('rir')):4s} {d.get('spontaneous_decline_last3')}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sh = sub.add_parser("show")
    sh.add_argument("dir", type=Path)
    st = sub.add_parser("set")
    st.add_argument("dir", type=Path)
    st.add_argument("--rir", type=int, choices=range(0, 6))
    st.add_argument("--decline", choices=["y", "n"])
    st.add_argument("--note")
    st.add_argument("--condition")
    a = ap.parse_args()

    if a.cmd == "list":
        return cmd_list()
    path = a.dir / "meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    if a.cmd == "show":
        slim = {k: v for k, v in meta.items() if k != "config_snapshot"}
        print(json.dumps(slim, indent=2, ensure_ascii=False))
        return 0
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    if a.rir is not None:
        meta["rir"] = a.rir
        meta["rir_entered_late"] = True
        meta["rir_entered_at"] = now
    if a.decline is not None:
        meta["spontaneous_decline_last3"] = a.decline == "y"
    if a.note:
        meta.setdefault("notes_late", []).append({"at": now, "text": a.note})
    if a.condition:
        meta.setdefault("session", {})["condition"] = a.condition
        meta.setdefault("edits", []).append({"at": now, "field": "condition", "value": a.condition})
    write_json_atomic(path, meta)
    print(f"[updated] {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
