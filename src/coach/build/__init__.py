"""建置期工具（v1 程式碼包 B；02 §1 的「建置期」平面）。執行期不呼叫這裡的任何東西。

    uv run python -m coach.build all           # 肌群圖 + 示範人偶 + 語音（語音需網路）
    uv run python -m coach.build musclemap     # 只重畫肌群圖
    uv run python -m coach.build mannequin     # 只重畫示範人偶
    uv run python -m coach.build cues          # 只合成語音（tools/synth_cues.py --scope all）
"""

from pathlib import Path

from coach.core.paths import REPO_ROOT

GENERATED_DIR = REPO_ROOT / "src" / "coach" / "web" / "static" / "generated"
BODYMAP_DIR = REPO_ROOT / "assets" / "bodymap"


def inputs_hash() -> str:
    """建置產物的輸入（catalog、知識包、肌群詞彙、人體多邊形、rig）——/health 用來判斷產物是否過期。"""
    import hashlib

    h = hashlib.sha256()
    files = sorted([*(REPO_ROOT / "catalog").glob("*.yaml"),
                    *(REPO_ROOT / "knowledge" / "packs").glob("*.yaml"),
                    REPO_ROOT / "knowledge" / "muscles.yaml", *BODYMAP_DIR.glob("*.json"),
                    REPO_ROOT / "src" / "coach" / "sim" / "rig.py",
                    REPO_ROOT / "src" / "coach" / "build" / "musclemap.py",
                    REPO_ROOT / "src" / "coach" / "build" / "mannequin.py"])
    for f in files:
        h.update(f.name.encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))   # Windows 換行不影響
    return h.hexdigest()[:16]


__all__ = ["BODYMAP_DIR", "GENERATED_DIR", "inputs_hash", "Path"]
