"""找出「這台電腦上哪個相機、用哪個 API 真的讀得到畫面」（W1 修正）。

    uv run python tools/camera_probe.py                 # 試 index 0–3 × (MSMF, DSHOW)，顯示縮圖拼貼
    uv run python tools/camera_probe.py --no-window     # 只印表（diagnose_windows.ps1 會用）
    uv run python tools/camera_probe.py --max-index 6

輸出：
  docs/devlog/env/camera_probe_<時間>.json   每次嘗試的結果
                                              （ok / not_opened / no_frames / black_frames）
  docs/devlog/env/camera_probe_<時間>.png    每個成功組合的縮圖（確認是哪一顆鏡頭、是否全黑）

讀法：
  * DSHOW 全部 not_opened、MSMF 有 ok → 內建 MIPI 鏡頭，正常，coach 的 api: auto 會自動選 MSMF。
  * 全部 not_opened → 權限 / 被其他程式占用 / 驅動。先開 Windows「相機」App 確認能不能看到畫面。
  * black_frames → 實體遮蓋片、相機快捷鍵（Fn+鏡頭圖示）、或隱私設定。
  * 最後一行「auto would pick」= 用預設 config 啟動 coach 時實際會選到的組合。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np

from coach.core.config import load_config
from coach.source.camera import CameraOpenError, open_camera, probe_cameras

REPO = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-index", type=int, default=4)
    ap.add_argument("--no-window", action="store_true")
    a = ap.parse_args()

    import cv2

    print("probing ... (MSMF can take a few seconds per index)")
    res = probe_cameras(max_index=a.max_index)
    for att in res.attempts:
        print("  " + att.short())

    cfg = load_config()
    try:
        cap, chosen, _ = open_camera(cfg.source.camera)
        cap.release()
        verdict = f"auto would pick: {chosen.short()}"
    except CameraOpenError:
        verdict = ("auto would pick: NOTHING "
                   "(see reasons above; docs/setup/06_windows_troubleshooting.md)")
    print(verdict)

    out_dir = REPO / "docs" / "devlog" / "env"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"camera_probe_{time.strftime('%Y%m%d_%H%M%S')}"
    stem.with_suffix(".json").write_text(json.dumps(
        {"attempts": [asdict(x) for x in res.attempts], "verdict": verdict}, indent=2),
        encoding="utf-8")
    if res.thumbnails:
        tiles = []
        for key, img in res.thumbnails.items():
            t = img.copy()
            cv2.putText(t, key, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
            tiles.append(t)
        while len(tiles) % 2:
            tiles.append(np.zeros_like(tiles[0]))
        rows = [np.hstack(tiles[i:i + 2]) for i in range(0, len(tiles), 2)]
        mosaic = np.vstack(rows)
        cv2.imwrite(str(stem.with_suffix(".png")), mosaic)
        if not a.no_window:
            cv2.imshow("camera probe (any key to close)", mosaic)
            cv2.waitKey(0)
            cv2.destroyAllWindows()
    print(f"[saved] {stem}.json" + (" / .png" if res.thumbnails else ""))
    return 0 if "NOTHING" not in verdict else 1


if __name__ == "__main__":
    sys.exit(main())
