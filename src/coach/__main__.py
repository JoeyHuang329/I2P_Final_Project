"""`uv run python -m coach ...`（建議）或 `uv run coach ...`

★ 在開了 Smart App Control 的 Windows 上，一律用 `uv run python -m coach`，
  不要用 `uv run coach`（後者會執行 .venv/Scripts/coach.exe 這個未簽章的啟動器，可能被擋）。

    uv run python -m coach --print-config                     # 合併後 config（含套用了哪些層）
    uv run python -m coach                                    # W1：幾何檢視（骨架、方位角、膝角）
    uv run python -m coach --exercise squat --view lateral --subject s01
                                                              # W2：架機檢核 → 計數 → 自動錄檔
    uv run python -m coach --exercise squat --condition half  # 刻意半程的一組（T2.4 擬合用）
    uv run python -m coach --exercise pushup --view lateral   # W3：伏地挺身（姿勢閘門 + RepFSM）
    uv run python -m coach --exercise plank --flash           # W3：棒式計時 + 塌腰 L0 語音（--flash：T3.6）
    uv run python -m coach --exercise plank --lang en         # 英文（視窗中按 l 隨時切換）
    uv run python -m coach --profile synthetic --exercise squat   # 無攝影機、無模型
    uv run python -m coach --set perception.tier1.model=lite  # 一次性覆寫
    uv run python -m coach --log-csv data/traces/turn.csv     # 逐幀紀錄（轉圈 / 0-45-90 驗證）
    uv run python -m coach --list                             # 已註冊的 backend / source
    uv run python -m coach --list-variations                  # v1：13 張變化卡
    uv run python -m coach --variation pu_incline             # v1：處方迴圈（擺位由卡片決定）
    uv run python -m coach --variation sq_std --slow          # v1：加上 K4「慢慢下」
    uv run python -m coach --profile synthetic --variation sq_wide --headless   # v1：無鏡頭驗證
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from coach.core.config import ConfigError, load_config, snapshot


def main(argv: list[str] | None = None) -> int:
    # Windows 終端機預設編碼可能不是 UTF-8；避免印出中文 config 時崩潰
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(prog="coach")
    ap.add_argument("--profile")
    ap.add_argument("--user")
    ap.add_argument("--set", nargs="*", default=[], dest="cli", metavar="KEY=VALUE")
    ap.add_argument("--print-config", action="store_true")
    ap.add_argument("--list", action="store_true", help="list registered backends/sources")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--log-csv", type=Path)
    ap.add_argument("--max-frames", type=int)
    ap.add_argument("--calib", type=Path, help="load a saved standing calibration JSON")
    ap.add_argument("--exercise", choices=["squat", "pushup", "plank", "burpee", "leg_raise", "jack"],
                    help="W2 set mode: setup check -> rep counting -> recording")
    ap.add_argument("--view", choices=["frontal", "lateral", "oblique", "oblique_lateral"])
    ap.add_argument("--variation", help="v1: variation card id from catalog/*.yaml, e.g. pu_incline")
    ap.add_argument("--slow", action="store_true", help="v1: K4 slow-eccentric switch (~3 s down)")
    ap.add_argument("--list-variations", action="store_true", help="v1: list catalog cards")
    ap.add_argument("--subject", help="subject id written to meta.json, e.g. s01")
    ap.add_argument("--condition", help="normal | half | pattern:FFHFFH... | error:<CODE>")
    ap.add_argument("--lang", choices=["zh_TW", "en"], help="UI and voice language (key l toggles)")
    ap.add_argument("--no-audio", action="store_true", help="no sound (cue events still logged)")
    ap.add_argument("--flash", action="store_true",
                    help="flash the screen border on every L0 cue (T3.6 high-speed video)")
    ap.add_argument("--no-record", action="store_true")
    ap.add_argument("--no-setup-check", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(levelname)s %(name)s: %(message)s")
    cli = list(a.cli)
    if a.list_variations:
        from coach.catalog import load_catalog
        for v in sorted(load_catalog().values(), key=lambda v: (v.exercise, v.difficulty, v.id)):
            knobs = ", ".join(f"{k.knob}:{k.metric}{list(k.expect)}" for k in v.knobs) or "-"
            view = f"{v.setup_view}->{v.view}" if v.two_stage else v.view
            print(f"{v.id:11s} {v.exercise:6s} {v.axis:10s} d{v.difficulty} view={view:16s} {knobs}")
        return 0
    if a.exercise in ("burpee", "leg_raise", "jack") and not a.variation:
        a.variation = {"burpee": "bu_std", "leg_raise": "lr_double", "jack": "jj_std"}[a.exercise]
    if a.variation:
        from coach.catalog import CatalogError, load_catalog, variation_cli
        try:
            cat = load_catalog()
        except CatalogError as e:
            print(e, file=sys.stderr)
            return 2
        if a.variation not in cat:
            print(f"unknown variation '{a.variation}'. Known: {sorted(cat)}", file=sys.stderr)
            return 2
        if a.exercise and a.exercise != cat[a.variation].exercise:
            print(f"--exercise {a.exercise} conflicts with {a.variation}", file=sys.stderr)
            return 2
        cli = variation_cli(a.variation, cat) + cli
        a.exercise = None
        a.view = a.view if a.view else None
        if a.view:
            print(f"[warn] --view {a.view} overrides the card's camera placement", file=sys.stderr)
    if a.slow:
        cli.append("session.slow_eccentric=true")
    for flag, key in ((a.exercise, "session.exercise"), (a.view, "session.view"),
                      (a.subject, "session.subject_id"), (a.condition, "session.condition"),
                      (a.lang, "run.lang")):
        if flag:
            cli.append(f"{key}={flag}")
    if a.no_record:
        cli.append("recording.enabled=false")
    if a.no_audio:
        cli.append("audio.enabled=false")
    if a.flash:
        cli.append("ui.flash_on_cue=true")
    if a.no_setup_check:
        cli.append("setup.enabled=false")
    try:
        cfg = load_config(profile=a.profile, user=a.user, cli=cli)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2

    if a.print_config:
        print(snapshot(cfg))
        return 0

    if a.list:
        from coach.plugins import load_all
        load_all()
        from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
        print("pose backends :", POSE_BACKENDS.keys())
        print("frame sources :", FRAME_SOURCES.keys())
        return 0

    from coach.app.live import run
    from coach.perception.models import ModelChecksumError, ModelMissingError

    try:
        run(cfg, headless=a.headless or not cfg.ui.overlay, log_csv=a.log_csv,
            max_frames=a.max_frames, calib_path=a.calib)
    except (ModelMissingError, ModelChecksumError) as e:
        print(f"[model] {e}", file=sys.stderr)
        return 3
    except RuntimeError as e:
        print(f"[runtime] {e}", file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
