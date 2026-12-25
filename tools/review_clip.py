"""檢討一段錄影：到底哪裡沒算到、骨架在哪裡亂掉（2026-12-26 實測後新增；docs/v4/E09 §3）。

    uv run python tools/review_clip.py --list                       # 最近 20 段：時間、卡片、結果
    uv run python tools/review_clip.py 2026-12-26_0233              # 名稱開頭相符的每一段都處理
    uv run python tools/review_clip.py 2026-12-26_023345 --slow 2   # 影片放慢兩倍

每一段輸出到 <COACH_DATA_DIR>/reviews/<錄檔>/：
    review.mp4   原影片＋骨架（藍 = 左、橘 = 右；細線 = 看不清楚，系統不採用），下方是訊號曲線
    sheet.jpg    關鍵時刻總表，不必看影片也能知道發生什麼事
    report.md    文字診斷：每一下的結果、各關節看得清楚的比例、骨架跳動、沒有訊號的原因

只讀取錄檔，不改任何設定。用現在的程式重算，所以改了門檻之後可以重跑比較。
sheet.jpg 與 review.mp4 有您的影像：不進 Git，要不要傳給別人由您決定；report.md 沒有影像。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from coach import i18n  # noqa: E402
from coach.recording.review import Row, _idx, joint_quality, movie, replay, report, sheet  # noqa: E402, F401


def listing(root: Path) -> None:
    for d in sorted((p for p in root.iterdir() if (p / "meta.json").is_file()), reverse=True)[:20]:
        try:
            m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except ValueError:
            continue
        s, frames = m.get("summary") or {}, (m.get("stats") or {}).get("frames")
        hold = s.get("hold")
        res = f"{hold['effective_s']:.0f} 秒" if hold else f"{s.get('reps_valid')}/{s.get('reps_attempted')}"
        print(f"{d.name[:26]:28s}{(m.get('session') or {}).get('variation') or '-':12s}{res:>8s}"
              + ("   0 幀，沒錄到" if frames == 0 else ""))


def main(argv=None) -> int:
    from coach.eval.common import sessions_root

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="*", help="錄檔資料夾名稱的開頭，例如 2026-12-26_0233")
    ap.add_argument("--list", action="store_true", help="列出最近的錄檔")
    ap.add_argument("--slow", type=float, default=1.0, help="影片放慢幾倍")
    ap.add_argument("--lang", choices=i18n.LANGS, default="zh_TW", help="報告與影片上的文字")
    ap.add_argument("--no-video", action="store_true", help="只要總表與文字診斷（快很多）")
    ap.add_argument("--sessions", type=Path, help="錄檔資料夾")
    ap.add_argument("--out", type=Path, help="輸出資料夾")
    a = ap.parse_args(argv)
    i18n.set_lang(a.lang)
    root = a.sessions or sessions_root()
    if a.list or not a.name:
        listing(root)
        return 0
    if a.slow <= 0:
        ap.error("--slow 要大於 0")
    found = sorted({d for n in a.name for d in root.glob(f"{n}*") if (d / "tier1.npz").is_file()})
    if not found:
        print(f"找不到開頭是 {' '.join(a.name)} 的錄檔。用 --list 看有哪些。", file=sys.stderr)
        return 1
    failed = 0
    for d in found:
        try:
            c = replay(d)
        except Exception as e:                             # noqa: BLE001  一段壞掉不影響其他段
            print(f"[skip] {d.name}: {e}", file=sys.stderr)
            failed += 1
            continue
        out = (a.out or root.parent / "reviews") / d.name
        out.mkdir(parents=True, exist_ok=True)
        text = report(c)
        (out / "report.md").write_text(text, encoding="utf-8")
        sheet(c, out / "sheet.jpg")
        if not a.no_video:
            movie(c, out / "review.mp4", a.slow)
        print(text)
        print(f"→ {out}\n")
    return 1 if failed == len(found) else 0


if __name__ == "__main__":
    sys.exit(main())
