"""ground_truth.csv: one row per recording, filled in by a human while watching the video.

Columns (all strings in the CSV; empty = unknown):

    session        recording directory name (e.g. 2026-11-23_013617_s01_squat_lateral)
    card           variation id (auto-filled from meta)
    condition      free tag, e.g. normal / dim / fast / sag / valgus / half (auto-filled from meta)
    slow           1 if the K4 "slow down" switch was on (auto-filled)
    true_attempted reps the person actually tried
    true_valid     reps that a coach would count
    faults         per-rep faults: "2:PU_SAG;4:PU_SAG"  (rep index starts at 1)
    knobs          measured truth of static knobs: "incline=22;width=1.1"
    notes          anything

The Day 2 preparation sheet (pack B) used an older header; it is read transparently and rewritten
in the new format on the next save:

    session,card,condition,my_count_valid,my_count_attempted,my_error_reps,note
    my_error_reps "3,6" (rep numbers only) → faults; the codes come from the condition, e.g.
    condition "error:PU_SAG+K3" → {3: PU_SAG, 6: PU_SAG}. Knob errors (K1–K4) are not safety faults.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

LEGACY = {"my_count_valid": "true_valid", "my_count_attempted": "true_attempted", "note": "notes"}
COLS = ["session", "card", "condition", "slow", "true_attempted", "true_valid", "faults", "knobs", "notes"]


@dataclass
class GTRow:
    session: str
    card: str = ""
    condition: str = ""
    slow: bool = False
    true_attempted: int | None = None
    true_valid: int | None = None
    faults: dict[int, set[str]] = field(default_factory=dict)
    knobs: dict[str, float] = field(default_factory=dict)
    notes: str = ""

    @property
    def has_counts(self) -> bool:
        return self.true_attempted is not None and self.true_valid is not None


def _int(s: str) -> int | None:
    s = (s or "").strip()
    return int(float(s)) if s else None


def condition_codes(condition: str) -> set[str]:
    """'error:PU_SAG+K3' → {'PU_SAG'}: the safety codes the person was told to perform."""
    c = (condition or "").strip()
    if not c.lower().startswith("error:"):
        return set()
    parts = {x.strip().upper() for x in c.split(":", 1)[1].replace(",", "+").split("+")}
    return {x for x in parts if x and not (x[0] == "K" and x[1:].isdigit()) and x != "CONTACT"}


def parse_faults(s: str, condition: str = "") -> dict[int, set[str]]:
    out: dict[int, set[str]] = {}
    for part in (s or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            idx, code = part.split(":", 1)
            out.setdefault(int(idx), set()).add(code.strip().upper())
        else:                                    # legacy: rep number only, code from condition
            for code in condition_codes(condition) or {"ERROR"}:
                out.setdefault(int(part), set()).add(code)
    return out


def parse_knobs(s: str) -> dict[str, float]:
    out = {}
    for part in (s or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = float(v)
    return out


def fmt_faults(f: dict[int, set[str]]) -> str:
    return ";".join(f"{i}:{c}" for i in sorted(f) for c in sorted(f[i]))


def fmt_knobs(k: dict[str, float]) -> str:
    return ";".join(f"{a}={b:g}" for a, b in k.items())


def load(path: Path) -> list[GTRow]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            r = {LEGACY.get((k or "").strip(), (k or "").strip()): v for k, v in r.items()}
            if not (r.get("session") or "").strip() or r["session"].startswith("#"):
                continue
            if "my_error_reps" in r and not r.get("faults"):
                r["faults"] = r["my_error_reps"]
            rows.append(GTRow(session=r["session"].strip(), card=(r.get("card") or "").strip(),
                              condition=(r.get("condition") or "").strip(),
                              slow=(r.get("slow") or "").strip() in ("1", "true", "yes"),
                              true_attempted=_int(r.get("true_attempted", "")),
                              true_valid=_int(r.get("true_valid", "")),
                              faults=parse_faults(r.get("faults", ""), r.get("condition", "")), knobs=parse_knobs(r.get("knobs", "")),
                              notes=(r.get("notes") or "").strip()))
    return rows


def save(path: Path, rows: list[GTRow]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:   # BOM: Excel opens it as UTF-8
        w = csv.writer(fh)
        w.writerow(COLS)
        for r in rows:
            w.writerow([r.session, r.card, r.condition, int(r.slow),
                        "" if r.true_attempted is None else r.true_attempted,
                        "" if r.true_valid is None else r.true_valid,
                        fmt_faults(r.faults), fmt_knobs(r.knobs), r.notes])


def row_from_meta(session_dir: Path) -> GTRow:
    meta = json.loads((session_dir / "meta.json").read_text(encoding="utf-8"))
    s = meta.get("session") or {}
    return GTRow(session=session_dir.name, card=s.get("variation") or "",
                 condition=s.get("condition") or "", slow=bool(s.get("slow_eccentric")),
                 notes=s.get("notes") or "")


def upsert(path: Path, row: GTRow) -> list[GTRow]:
    rows = [r for r in load(path) if r.session != row.session] + [row]
    rows.sort(key=lambda r: r.session)
    save(path, rows)
    return rows


def template(path: Path, sessions_root: Path, only_complete: bool = True, since: str = "") -> list[GTRow]:
    """Add a row (with blanks) for every recording that is not in the CSV yet. Never overwrites.
    since: only recordings whose directory name (YYYY-MM-DD_HHMMSS_...) sorts at or after it."""
    rows = load(path)
    have = {r.session for r in rows}
    for d in sorted(p for p in sessions_root.iterdir() if (p / "meta.json").exists()):
        if d.name in have or (since and d.name < since):
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        if only_complete and meta.get("status") != "complete":
            continue
        rows.append(row_from_meta(d))
    rows.sort(key=lambda r: r.session)
    save(path, rows)
    return rows
