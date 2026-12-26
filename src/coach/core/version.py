"""app_version：寫進每段錄檔的 meta.json（「這段資料是哪一版程式錄的？」）。"""

from __future__ import annotations

import functools
import subprocess
import sys

from coach import __version__
from coach.core.paths import REPO_ROOT


@functools.cache
def app_version() -> str:
    """例：0.2.0+g7a2c91d、0.2.0+g7a2c91d.dirty；不在 git repo 時就只有 0.2.0。"""
    if getattr(sys, "frozen", False) or not (REPO_ROOT / ".git").exists():
        return __version__
    try:
        sha = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        if not sha:
            return __version__
        dirty = subprocess.run(["git", "-C", str(REPO_ROOT), "status", "--porcelain",
                                "--untracked-files=no"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return f"{__version__}+g{sha}" + (".dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return __version__
