"""Shared helpers: where things live, small stats, markdown tables."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from coach.core.paths import REPO_ROOT, resolve_dir

OUT = REPO_ROOT / "docs" / "mvp" / "eval"
TBD = "⟨TBD⟩"


def data_dir() -> Path:
    from coach.core.config import load_config
    return resolve_dir(load_config().paths.data_dir, "COACH_DATA_DIR")


def default_gt() -> Path:
    """In the repo (small, hand-made, reviewable); the recordings themselves stay in COACH_DATA_DIR."""
    return REPO_ROOT / "docs" / "mvp" / "ground_truth.csv"


def sessions_root() -> Path:
    return data_dir() / "sessions"


def find_session(name: str, root: Path | None = None) -> Path:
    p = Path(name)
    if (p / "meta.json").exists():
        return p
    q = (root or sessions_root()) / name
    if (q / "meta.json").exists():
        return q
    raise FileNotFoundError(f"recording not found: {name} (looked in {root or sessions_root()})")


def stats(xs) -> dict:
    xs = [float(x) for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    a = np.asarray(xs)
    return {"n": len(xs), "mean": round(float(a.mean()), 3), "p50": round(float(np.percentile(a, 50)), 1),
            "p95": round(float(np.percentile(a, 95)), 1), "max": round(float(a.max()), 1)}


def table(header: list[str], rows: list[list]) -> list[str]:
    def f(x):
        if x is None:
            return "–"
        if isinstance(x, float):
            return f"{x:.3g}" if abs(x) < 1000 else f"{x:.0f}"
        return str(x)
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(f(x) for x in r) + " |" for r in rows]
    return out


def write(name: str, md: list[str], data: dict, out: Path = OUT) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str),
                                      encoding="utf-8")
    p = out / f"{name}.md"
    p.write_text("\n".join(md) + "\n", encoding="utf-8")
    return p


def card_thresholds(card: str | None, exercise: str) -> dict:
    """FSM bottom/top for figures, with the card's overrides applied."""
    from coach.core.config import load_config
    f = load_config().engine.fsm.get(exercise)
    d = {} if f is None else f.model_dump()
    rom = None
    if card:
        from coach.catalog import load_catalog
        spec = load_catalog()[card]
        d |= spec.fsm_overrides
        rom = next((list(k.expect) for k in spec.knobs if k.knob == "rom"), None)
    return {"bottom_enter": d.get("bottom_enter"), "top_enter": d.get("top_enter"),
            "signal": d.get("signal"), "rom_expect": rom}
