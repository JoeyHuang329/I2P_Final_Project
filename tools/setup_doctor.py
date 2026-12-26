"""架機檢核醫生（v1 包 C）：純文字逐項顯示七格的狀態、實際數值、合格範圍，結束時統計。

    uv run python tools/setup_doctor.py --variation pu_std                 # 開鏡頭，用該卡的擺位
    uv run python tools/setup_doctor.py --exercise squat --view frontal --seconds 20
    uv run python tools/setup_doctor.py --variation sq_std --replay "D:\\proj\\data\\sessions\\<目錄>"
    uv run python tools/setup_doctor.py --variation pu_std --scenario T3  # 印出情境 T3 的做法再開始

每 0.5 秒印一行，例：

    t= 3.5  ✓全身 ✓距離 ·水平 ✓視角 ✓光線 ✗不動  | 不動：抖動 0.052，需要 ≤ 0.030

結束（Ctrl+C 或 --seconds 到）時印出：每一格「失敗的時間比例」與最常見的原因，以及
「全部通過並維持 1 秒」第一次發生在第幾秒。測試情境見 docs/setup_test_scenarios.md。
"""

from __future__ import annotations

import argparse
import collections
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

MARK = {"pass": "✓", "fail": "✗", "unknown": "·"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variation")
    ap.add_argument("--exercise", choices=["squat", "pushup", "plank"])
    ap.add_argument("--view", choices=["frontal", "lateral", "oblique", "oblique_lateral"])
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--replay", type=Path, help="recording directory instead of the camera")
    ap.add_argument("--profile")
    ap.add_argument("--calib", type=Path)
    ap.add_argument("--lang", choices=["zh_TW", "en"], default="zh_TW")
    ap.add_argument("--every", type=float, default=0.5)
    ap.add_argument("--scenario", help="print a scenario from docs/setup_test_scenarios.md first")
    a = ap.parse_args(argv)

    from coach import i18n
    from coach.app.live import build
    from coach.app.pipeline import Tier1Pipeline
    from coach.app.setup_text import describe
    from coach.core.config import load_config
    from coach.engine.setup_check import SetupValidator
    from coach.geometry.calibration import Calibration

    i18n.set_lang(a.lang)
    cli: list[str] = []
    ex, view = a.exercise, a.view
    if a.variation:
        from coach.catalog import load_catalog
        spec = load_catalog()[a.variation]
        ex = ex or spec.exercise
        view = view or (spec.setup_view or spec.view)
    ex, view = ex or "squat", view or "lateral"
    cli += [f"session.exercise={ex}", f"session.view={view}"]
    profile = a.profile
    if a.replay:
        profile = "replay"
        cli += [f"source.replay.session={a.replay.as_posix()}", "source.replay.with_video=true"]
    cfg = load_config(profile=profile, cli=cli)
    if a.scenario:
        _print_scenario(a.scenario)
    src, backend, _ = build(cfg, realtime_synthetic=True)
    pipe = Tier1Pipeline(cfg, backend)
    calib = a.calib
    if calib is None:
        from coach.core.paths import resolve_dir
        p = resolve_dir(cfg.paths.data_dir, "COACH_DATA_DIR") / "calib" / "last_standing.json"
        calib = p if p.exists() else None
    if calib is not None:
        pipe.set_calibration(Calibration.load(calib))
    val = SetupValidator(cfg.setup, ex, view, cfg.filtering.min_visibility,
                         cfg.perception.tier1.num_poses)
    print(f"[doctor] exercise={ex} view={view} source={cfg.source.kind} "
          f"calib={'yes' if calib else 'no'}  (Ctrl+C to stop)")
    fails: dict[str, int] = collections.Counter()
    reasons: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    n, first_ready, t0, last = 0, None, None, -1e9
    try:
        for raw in src:
            st = pipe.step(raw)
            t0 = raw.ts if t0 is None else t0
            t = raw.ts - t0
            roll = pipe.calibration.roll_deg if pipe.calibration else None
            rep = val.step(st, roll)
            n += 1
            for c in rep.checks:
                if c.status == "fail":
                    fails[c.name] += 1
                    reasons[c.name][c.reason] += 1
            if rep.ready and first_ready is None:
                first_ready = t
            if t - last >= a.every:
                last = t
                marks = " ".join(f"{MARK[c.status]}{i18n.t('check.' + c.name)}" for c in rep.checks)
                why = " | ".join(f"{i18n.t('check.' + c.name)}：{describe(c)}"
                                 for c in rep.checks if c.status == "fail")
                held = f" 維持 {rep.held_s:.1f}s" if rep.all_pass else ""
                print(f"t={t:5.1f}  {marks}{held}  {('| ' + why) if why else ''}")
            if t >= a.seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        src.close()
        backend.close()
    print("\n[doctor] 失敗的時間比例（越低越好）：")
    for name in ("full_body", "distance", "level", "view", "lighting", "steady", "single_person"):
        k = fails.get(name, 0)
        top = reasons[name].most_common(1)
        why = f"  最常見：{i18n.t('reason.' + top[0][0])}" if top else ""
        print(f"  {i18n.t('check.' + name):8s} {100 * k / max(n, 1):5.1f}%{why}")
    when = f"t={first_ready:.1f}s" if first_ready is not None else "沒有發生"
    print(f"[doctor] 第一次「全部通過並維持 {cfg.setup.hold_s:.0f} 秒」：{when}")
    return 0


def _print_scenario(sid: str) -> None:
    doc = ROOT / "docs" / "setup_test_scenarios.md"
    if not doc.exists():
        return
    lines, on = [], False
    for line in doc.read_text(encoding="utf-8").splitlines():
        if line.startswith("### "):
            on = line[4:].startswith(sid)
        if on:
            lines.append(line)
    print("\n".join(lines) if lines else f"[doctor] scenario {sid} not found in {doc.name}")
    time.sleep(2.0)


if __name__ == "__main__":
    sys.exit(main())
