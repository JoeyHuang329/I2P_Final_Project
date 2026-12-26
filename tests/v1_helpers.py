"""v1 測試共用：用合成來源跑一組（headless、null 音訊），回傳摘要與錄檔事件。"""

from __future__ import annotations

from coach.app.live import run
from coach.catalog import load_catalog, synthetic_overrides, variation_cli
from coach.core.config import load_config
from coach.recording.session_io import load_session

PERIOD = 2.5


def card_seconds(vid: str, n_reps: int, slow: bool = False) -> tuple[float, float]:
    """(stand_s, seconds)：讓合成序列在處方確認之後剛好做完 n_reps 下。"""
    spec = load_catalog()[vid]
    cfg = load_config(profile="synthetic")
    stand = synthetic_overrides(spec, cfg.source.synthetic).get("stand_s", cfg.source.synthetic.stand_s)
    period = 4.0 if slow else PERIOD
    return stand, stand + period * n_reps + 0.6


def run_card(vid: str | None, cli: list[str] = (), seconds: float = 20.0) -> tuple[dict, list[dict]]:
    base = variation_cli(vid) if vid else []
    cfg = load_config(profile="synthetic", cli=[*base, f"source.synthetic.seconds={seconds}",
                                                f"source.synthetic.period_s={PERIOD}", *cli])
    summ = run(cfg, headless=True)
    events = load_session(summ.recording_dir).events if summ.recording_dir else []
    return summ.session, events


def kinds(events: list[dict], kind: str) -> list[dict]:
    return [e for e in events if e.get("kind") == kind]


def cue_ids(events: list[dict]) -> list[str]:
    return [e["cue_id"] for e in events if e.get("kind") == "cue"]
