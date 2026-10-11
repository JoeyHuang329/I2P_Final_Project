"""環境指紋（新增任務 T0.7）：把「這台機器現在長什麼樣」寫成一份 markdown。

    uv run python tools/env_report.py                 # 寫到 docs/devlog/env/<主機名>_<日期>.md
    uv run python tools/env_report.py --no-camera     # 不探測攝影機（避免佔用）

用途：
1. 報告的「實驗環境」章節直接引用（CPU/GPU/驅動/套件版本）。
2. laptop_demo 每週硬檢查點：與上週的報告 diff，任何版本漂移一眼看出。
3. Demo 當天在會場跑一次，確認是同一台機器、同一組模型。
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PKGS = ["mediapipe", "opencv-contrib-python", "numpy", "scipy", "omegaconf", "pydantic",
        "sounddevice", "soundfile", "pytest"]


def run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception as e:
        return f"(unavailable: {e.__class__.__name__})"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-camera", action="store_true")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()

    lines = [f"# Environment report — {socket.gethostname()} — {time.strftime('%Y-%m-%d %H:%M')}",
             "", "## System", "",
             f"- OS: {platform.platform()}",
             f"- CPU: {platform.processor() or platform.machine()} ({os.cpu_count()} logical)",
             f"- Python: {sys.version.split()[0]} ({sys.executable})",
             f"- uv: {run(['uv', '--version'])}",
             f"- git: {run(['git', '--version'])}",
             f"- commit: {_git_commit()}",
             f"- python ssl: {_ssl_status()}",
             f"- Smart App Control: {_sac_state()}"]
    if shutil.which("nvidia-smi"):
        lines += ["", "## GPU", "", "```",
                  run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,pstate",
                       "--format=csv"]), "```"]
    lines += ["", "## Packages", "", "| package | version |", "|---|---|"]
    for p in PKGS:
        try:
            lines.append(f"| {p} | {md.version(p)} |")
        except md.PackageNotFoundError:
            lines.append(f"| {p} | (not installed) |")
    # 雙 OpenCV 衝突檢查
    dup = [p for p in ("opencv-python", "opencv-python-headless") if _installed(p)]
    if dup:
        lines.append(f"\n> ⚠ also installed: {dup} — conflicts with opencv-contrib-python")

    from coach.core.paths import resolve_dir
    from coach.perception.models import read_lock, sha256_of

    mdir = resolve_dir("models", "COACH_MODELS_DIR")
    lock = read_lock()
    lines += ["", "## Models", "", f"dir: `{mdir}`", ""]
    for f in sorted(mdir.glob("*.task")):
        h = sha256_of(f)
        status = "ok" if lock.get(f.name, {}).get("sha256") == h else "NOT IN LOCK / MISMATCH"
        lines.append(f"- {f.name}  `{h[:16]}…`  {status}")

    try:
        import sounddevice as sd

        lines += ["", "## Audio host APIs", ""]
        for h in sd.query_hostapis():
            o = h["default_output_device"]
            name = sd.query_devices(o)["name"] if o >= 0 else "-"
            lines.append(f"- {h['name']}: default out = {name}")
    except Exception as e:
        lines.append(f"\n(audio query failed: {e})")

    if not a.no_camera:
        from coach.source.camera import probe_cameras

        res = probe_cameras(max_index=4)
        lines += ["", "## Cameras (requested 1280x720@30, MJPG then default)", ""]
        lines += [f"- {att.short()}" for att in res.attempts]

    out = a.out or (REPO / "docs" / "devlog" / "env" /
                    f"{socket.gethostname()}_{time.strftime('%Y%m%d')}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n[saved] {out}")
    return 0


def _git_commit() -> str:
    if not (REPO / ".git").exists():
        return "(not a git repository yet)"
    h = run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"]) or "(no commits)"
    dirty = bool(run(["git", "-C", str(REPO), "status", "--porcelain"]))
    return f"`{h}` dirty={dirty}"


def _ssl_status() -> str:
    try:
        import ssl

        return ssl.OPENSSL_VERSION
    except Exception as e:  # Smart App Control 擋下 _ssl.pyd 時
        return f"UNAVAILABLE ({e!r})"


def _sac_state() -> str:
    if sys.platform != "win32":
        return "n/a"
    try:
        import winreg

        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\CI\Policy")
        v, _ = winreg.QueryValueEx(k, "VerifiedAndReputablePolicyState")
        return {0: "Off", 1: "On", 2: "Evaluation"}.get(v, f"unknown({v})")
    except OSError:
        return "unknown"


def _installed(name: str) -> bool:
    try:
        md.version(name)
        return True
    except md.PackageNotFoundError:
        return False


if __name__ == "__main__":
    sys.exit(main())
