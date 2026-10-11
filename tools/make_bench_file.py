"""T0.5：產生一個「不可壓縮」的 50 MB 測試檔，量 筆電 → Google Drive → Colab 這條路有多快。

    uv run python tools/make_bench_file.py            # → data/bench/bench_50MB.bin + .sha256

為什麼不用計畫書的 np.random.rand(3000,33,3)：那只有 1.2 MB，而且 savez_compressed
對它的壓縮率會讓量到的速度失真。W8 要傳的是 100–400 MB 的 mp4（本身已壓縮、不可再壓），
所以測試檔必須同樣是不可壓縮的隨機位元組。

量法（擇一，結果寫進 docs/devlog/w0_colab.md）：
  A. 瀏覽器：drive.google.com → 上傳 bench_50MB.bin 到 MyDrive/coach/bench/，手機碼表計時。
  B. rclone（可腳本化，W8 會用到）：
       rclone copy data\\bench\\bench_50MB.bin gdrive:coach/bench --progress --stats-one-line
     最後一行的平均速度即為答案。
接著在 Colab 跑 notebooks/00_smoke.ipynb，它會驗證 SHA-256 並量 Colab 端的讀取速度。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys

from coach.core.paths import resolve_dir


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mb", type=int, default=50)
    a = ap.parse_args()
    out = resolve_dir("data", "COACH_DATA_DIR") / "bench" / f"bench_{a.mb}MB.bin"
    out.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with out.open("wb") as f:
        for _ in range(a.mb):
            b = os.urandom(1 << 20)
            h.update(b)
            f.write(b)
    out.with_suffix(".sha256").write_text(h.hexdigest() + "\n", encoding="utf-8")
    print(f"[saved] {out}\n sha256 {h.hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
