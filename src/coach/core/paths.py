"""Repo 與資料路徑。

所有「資料放哪」的決定集中在這裡，讓 D:\\proj\\data 這種本機路徑只出現在環境變數，
不出現在程式碼或進版控的 YAML。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = (Path(sys._MEIPASS) if getattr(sys, "frozen", False)
             else Path(__file__).resolve().parents[3])
CONFIG_DIR = REPO_ROOT / "config"


def resolve_dir(configured: str, env_var: str) -> Path:
    """環境變數優先；否則相對於 repo 根目錄解析 config 中的路徑。"""
    raw = os.environ.get(env_var) or configured
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = REPO_ROOT / p
    return p
