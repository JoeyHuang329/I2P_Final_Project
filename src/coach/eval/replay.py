"""Replay one recording with the *current* code, using the card, K4 switch and calibration it was
recorded with. Live summaries in meta.json are what the user heard; replay is what the code does now."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path


def meta(session_dir: Path) -> dict:
    return json.loads((Path(session_dir) / "meta.json").read_text(encoding="utf-8"))


def replay_cli(m: dict, session_dir: Path) -> list[str]:
    s = m.get("session") or {}
    cli = [f"source.replay.session={Path(session_dir).as_posix()}"]
    if s.get("variation"):
        from coach.catalog import variation_cli
        cli += variation_cli(s["variation"])
    else:
        cli += [f"session.exercise={s.get('exercise')}", f"session.view={s.get('view', 'lateral')}"]
    if s.get("side_only_squat"):
        cli.append("session.side_only_squat=true")
    if s.get("slow_eccentric"):
        cli.append("session.slow_eccentric=true")
    return cli


def replay(session_dir: Path, cli: list[str] = (), use_calib: bool = True, quiet: bool = True) -> dict:
    """Returns the SessionSummary dict (with reps)."""
    import contextlib
    import io

    from coach.app.live import run
    from coach.core.config import load_config

    session_dir = Path(session_dir)
    m = meta(session_dir)
    cfg = load_config(profile="replay", cli=[*replay_cli(m, session_dir), "audio.backend='null'", *cli])
    calib = m.get("calibration_at_start") if use_calib else None
    with tempfile.TemporaryDirectory() as td:
        cpath = None
        if calib:
            cpath = Path(td) / "calib.json"
            cpath.write_text(json.dumps(calib), encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf) if quiet else contextlib.nullcontext():
            summ = run(cfg, headless=True, calib_path=cpath)
    return summ.session or {}


def live_summary(session_dir: Path) -> dict:
    return meta(session_dir).get("summary") or {}
