"""MediaPipe 模型檔的位置、下載網址與完整性驗證（新增任務 T0.7）。

MediaPipe 1.x 起 Python 套件只剩 Tasks API，PoseLandmarker 需要外部 .task 模型檔，
pip install 之後「當天就能跑」不再成立——少了模型檔會在第一次啟動時才爆。
models/models.lock.json（永遠在 repo 內）記錄每個模型的 SHA-256，第一次下載時寫入（請 commit），
之後任何機器下載到不同內容都會被擋下來，保證「實驗結果用的是同一個模型」。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from coach.core.paths import REPO_ROOT

# lock 檔永遠在 repo 內（進版控）；模型檔本身可以放在 COACH_MODELS_DIR 指到的任何地方
LOCK_PATH = REPO_ROOT / "models" / "models.lock.json"

POSE_MODEL_URLS = {
    variant: ("https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
              f"pose_landmarker_{variant}/float16/latest/pose_landmarker_{variant}.task")
    for variant in ("lite", "full", "heavy")
}


def pose_model_filename(variant: str) -> str:
    return f"pose_landmarker_{variant}.task"


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def read_lock(lock_path: Path = LOCK_PATH) -> dict[str, dict]:
    return json.loads(lock_path.read_text(encoding="utf-8")) if lock_path.exists() else {}


def write_lock(lock: dict[str, dict], lock_path: Path = LOCK_PATH) -> None:
    p = lock_path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class ModelMissingError(FileNotFoundError):
    pass


class ModelChecksumError(RuntimeError):
    pass


def resolve_pose_model(models_dir: Path, variant: str, verify: bool = True) -> Path:
    path = models_dir / pose_model_filename(variant)
    if not path.exists():
        raise ModelMissingError(
            f"{path} not found. Run:  uv run python tools/fetch_models.py --variant {variant}")
    if verify:
        entry = read_lock().get(path.name)
        if entry is not None and entry["sha256"] != sha256_of(path):
            raise ModelChecksumError(
                f"{path.name} sha256 mismatch with models.lock.json; "
                "re-download or update the lock")
    return path
