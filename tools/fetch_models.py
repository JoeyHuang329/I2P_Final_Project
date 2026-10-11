"""下載 MediaPipe Pose Landmarker 模型並以 SHA-256 鎖定（新增任務 T0.7）。

    uv run python tools/fetch_models.py                    # 下載 lite/full/heavy
    uv run python tools/fetch_models.py --variant full
    uv run python tools/fetch_models.py --verify           # 只驗證已存在的檔案

第一次下載時把 SHA-256 寫進 models/models.lock.json（請 commit 這個檔，不要 commit .task）。
之後在任何機器（筆電、工作站、CI）下載到不同內容都會失敗——
因為 URL 指向 "latest"，Google 若更新模型，我們要「知道」而不是默默換掉。
需要升級模型時：加 --update-lock，並在 devlog 記下原因。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from coach.core.paths import resolve_dir
from coach.perception.models import (
    POSE_MODEL_URLS,
    pose_model_filename,
    read_lock,
    sha256_of,
    write_lock,
)


def ssl_status() -> str:
    """'ok' 或失敗原因。Windows Smart App Control 擋掉 _ssl.pyd / libssl DLL 時會是 ImportError。"""
    try:
        import ssl

        return f"ok ({ssl.OPENSSL_VERSION})"
    except Exception as e:  # ImportError / OSError（os error 4551 = 應用程式控制原則封鎖）
        return f"unavailable: {e!r}"


def _download_urllib(url: str, tmp: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while chunk := r.read(1 << 16):
            f.write(chunk)
            got += len(chunk)
            if total:
                print(f"\r  {tmp.stem}: {got / 1e6:6.1f} / {total / 1e6:.1f} MB", end="")
    print()


def _download_curl(url: str, tmp: Path) -> None:
    """Windows 10/11 內建、由 Microsoft 簽章的 curl.exe——不受 Python ssl 是否可用影響。"""
    exe = shutil.which("curl.exe") or shutil.which("curl")
    if exe is None:
        raise RuntimeError("curl not found")
    subprocess.run([exe, "-fL", "--retry", "3", "-o", str(tmp), url], check=True)


def download(url: str, dst: Path) -> None:
    """先用 Python urllib；ssl 不可用或失敗時退回系統 curl。兩者都失敗才報錯。"""
    tmp = dst.with_suffix(dst.suffix + ".part")
    errors = []
    for name, fn in (("urllib", _download_urllib), ("curl", _download_curl)):
        if name == "urllib" and not ssl_status().startswith("ok"):
            errors.append(f"urllib skipped: python ssl {ssl_status()}")
            continue
        try:
            fn(url, tmp)
            tmp.replace(dst)
            if name != "urllib":
                print(f"  (downloaded via {name})")
            return
        except Exception as e:
            errors.append(f"{name}: {e!r}")
            tmp.unlink(missing_ok=True)
    raise RuntimeError("download failed:\n  " + "\n  ".join(errors) +
                       "\n  see docs/setup/06_windows_troubleshooting.md (Smart App Control)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["lite", "full", "heavy", "all"], default="all")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--update-lock", action="store_true")
    a = ap.parse_args()

    print(f"[python ssl] {ssl_status()}")
    models_dir = resolve_dir("models", "COACH_MODELS_DIR")
    models_dir.mkdir(parents=True, exist_ok=True)
    lock = read_lock()
    variants = ["lite", "full", "heavy"] if a.variant == "all" else [a.variant]
    rc = 0
    for v in variants:
        name = pose_model_filename(v)
        path = models_dir / name
        if not path.exists():
            if a.verify:
                print(f"[missing] {name}")
                rc = 1
                continue
            print(f"[download] {POSE_MODEL_URLS[v]}")
            try:
                download(POSE_MODEL_URLS[v], path)
            except RuntimeError as e:
                print(f"[error] {e}")
                rc = 1
                continue
        digest = sha256_of(path)
        entry = lock.get(name)
        if entry is None or a.update_lock:
            lock[name] = {"sha256": digest, "url": POSE_MODEL_URLS[v],
                          "bytes": path.stat().st_size}
            print(f"[lock] {name} {digest[:16]}…  (commit models/models.lock.json)")
        elif entry["sha256"] != digest:
            print(f"[MISMATCH] {name}: lock {entry['sha256'][:16]}… vs file {digest[:16]}…")
            rc = 1
        else:
            print(f"[ok] {name} {digest[:16]}…")
    if not a.verify:
        write_lock(lock)
    return rc


if __name__ == "__main__":
    sys.exit(main())
