"""T3.6 高速攝影延遲：把手機 240 fps 影片裡數出來的幀號換算成毫秒、算 P50 / P95。

    uv run python tools/latency_hs.py --template docs/devlog/w3_latency/hs_trials.csv   # 產生空白表
    （用 VLC 逐格看影片：按 e 前進一格；或任何能顯示幀號的剪輯軟體，把幀號填進表）
    uv run python tools/latency_hs.py docs/devlog/w3_latency/hs_trials.csv
    → docs/devlog/w3_latency/hs_result.md / .json

CSV 欄位（每一列 = 一次刻意塌腰）：
    trial     第幾次
    f_onset   塌腰在影像上「第一次看得出來」的幀號（身體線開始往下彎）
    f_flash   螢幕白框出現的幀號（config ui.flash_on_cue: true；沒拍到螢幕就留空）
    f_audio   警示音開始的幀號（影片有收音、能在波形上看到時；沒有就留空）
    fps       手機影片的幀率（預設 240；有些手機實際是 239.76 或 120）

輸出三個量：
    onset → audio   = 使用者感受到的總延遲（計畫的驗收指標：P95 ≤ 200 ms）
    onset → flash   = 視覺管線 + 螢幕顯示延遲（不含音訊）
    flash → audio   = 音訊路徑（含驅動與喇叭）

★ 手機慢動作影片的聲音：iPhone 與多數 Android 的 240 fps 影片會錄音，但「播放時」聲音會被拉慢或靜音。
  請用電腦打開原始檔（不要用手機相簿的慢動作播放），在剪輯軟體裡看波形。
  若完全沒有聲音軌：只填 f_flash，再加上 tools/audio_latency.py 量到的音訊往返延遲的一半做估計（報告要註明）。
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

from coach.core.paths import REPO_ROOT

OUT = REPO_ROOT / "docs" / "devlog" / "w3_latency"
TEMPLATE = "trial,f_onset,f_flash,f_audio,fps\n" + "".join(f"{i},,,,240\n" for i in range(1, 11))


def _num(x: str) -> float | None:
    x = (x or "").strip()
    return float(x) if x else None


def compute(rows: list[dict]) -> dict:
    per = []
    for r in rows:
        fps = _num(r.get("fps")) or 240.0
        on, fl, au = _num(r.get("f_onset")), _num(r.get("f_flash")), _num(r.get("f_audio"))
        if on is None:
            continue
        per.append({"trial": r.get("trial"),
                    "onset_to_audio_ms": None if au is None else (au - on) / fps * 1000,
                    "onset_to_flash_ms": None if fl is None else (fl - on) / fps * 1000,
                    "flash_to_audio_ms": None if (fl is None or au is None) else (au - fl) / fps * 1000})

    def st(key):
        xs = [p[key] for p in per if p[key] is not None]
        if not xs:
            return {"n": 0}
        a = np.asarray(xs)
        return {"n": len(xs), "p50": round(float(np.percentile(a, 50)), 1),
                "p95": round(float(np.percentile(a, 95)), 1), "min": round(float(a.min()), 1),
                "max": round(float(a.max()), 1)}

    summary = {k: st(k) for k in ("onset_to_audio_ms", "onset_to_flash_ms", "flash_to_audio_ms")}
    p95 = summary["onset_to_audio_ms"].get("p95")
    return {"trials": per, "summary": summary, "target_p95_ms": 200,
            "pass": None if p95 is None else bool(p95 <= 200)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", nargs="?", type=Path)
    ap.add_argument("--template", type=Path, help="write an empty 10-trial CSV here")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    if a.template:
        a.template.parent.mkdir(parents=True, exist_ok=True)
        a.template.write_text(TEMPLATE, encoding="utf-8")
        print(f"[saved] {a.template}")
        return 0
    if a.csv is None:
        ap.error("give a CSV or --template")
    with a.csv.open(encoding="utf-8-sig") as fh:
        res = compute(list(csv.DictReader(fh)))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "hs_result.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    s = res["summary"]
    lines = ["# 高速攝影延遲（T3.6）", "", "| 量 | n | P50 (ms) | P95 (ms) | min | max |",
             "|---|---|---|---|---|---|"]
    for k, name in (("onset_to_audio_ms", "動作 → 聲音（總延遲）"), ("onset_to_flash_ms", "動作 → 螢幕閃框"),
                    ("flash_to_audio_ms", "閃框 → 聲音（音訊路徑）")):
        x = s[k]
        lines.append(f"| {name} | {x.get('n', 0)} | {x.get('p50', '–')} | {x.get('p95', '–')} | "
                     f"{x.get('min', '–')} | {x.get('max', '–')} |")
    verdict = {True: "✅ P95 ≤ 200 ms", False: "❌ P95 > 200 ms：照 runbook_w3 T3.6 的順序排查",
               None: "（沒有 f_audio，無法判定）"}[res["pass"]]
    lines += ["", f"目標：P95 ≤ 200 ms → {verdict}"]
    (a.out / "hs_result.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
