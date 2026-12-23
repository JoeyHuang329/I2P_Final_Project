"""Python 比例守門（D18；02 §9）：依 GitHub Linguist 的主要規則估算語言條。

    uv run python tools/lang_share.py                 # 表格
    uv run python tools/lang_share.py --warn-below 70 # CI：低於 70% 時印出警告（不讓 CI 失敗）

規則（與 Linguist 大致相同）：只算 git 追蹤的檔案；排除 linguist-documentation（docs/、notebooks/）、
linguist-generated（web/static/generated/）、linguist-vendored（web/static/vendor/）、資料格式（YAML、JSON、Markdown、CSV、圖片、音檔）。
計量單位是位元組（Linguist 也是）。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LANG = {".py": "Python", ".html": "HTML", ".css": "CSS", ".js": "JavaScript", ".mjs": "JavaScript", ".ps1": "PowerShell",
        ".cmd": "Batchfile", ".bat": "Batchfile", ".sh": "Shell", ".ipynb": "Jupyter Notebook"}
EXCLUDE_PREFIX = ("docs/", "notebooks/", "src/coach/web/static/generated/",
                  "src/coach/web/static/vendor/")


def files() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
        return out.stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return [str(p.relative_to(ROOT)).replace("\\", "/") for p in ROOT.rglob("*")
                if p.is_file() and ".venv" not in p.parts and ".git" not in p.parts]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--warn-below", type=float, default=None)
    a = ap.parse_args(argv)
    c: Counter[str] = Counter()
    for f in files():
        if f.startswith(EXCLUDE_PREFIX):
            continue
        lang = LANG.get(Path(f).suffix.lower())
        p = ROOT / f
        if lang and p.exists():
            c[lang] += p.stat().st_size
    total = sum(c.values()) or 1
    for lang, n in c.most_common():
        print(f"{lang:18s} {100 * n / total:6.2f}%  {n:>9,d} B")
    py = 100 * c["Python"] / total
    if a.warn_below is not None and py < a.warn_below:
        print(f"::warning::Python share {py:.1f}% < {a.warn_below:.0f}% (D18)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
