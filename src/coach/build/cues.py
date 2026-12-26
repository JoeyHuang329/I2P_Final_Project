"""語音建置（D20）：包一層 tools/synth_cues.py，合成全部 97 句（反射軌＋認知軌）× 兩語言。

edge 失敗（無網路、被擋）→ 自動改用 sapi（Windows 內建語音）；仍失敗 → 回傳非 0，
執行期會退回警示音（Demo 前必須解決，/health 會亮紅燈）。
"""

from __future__ import annotations

import subprocess
import sys

from coach.core.paths import REPO_ROOT

TOOL = REPO_ROOT / "tools" / "synth_cues.py"


def build(engine: str = "edge", fallback: bool = True) -> int:
    def run(eng: str) -> int:
        cmd = [sys.executable, str(TOOL), "--engine", eng, "--lang", "all", "--scope", "all"]
        print("[build] " + " ".join(cmd[1:]))
        return subprocess.call(cmd, cwd=str(REPO_ROOT))

    rc = run(engine)
    if rc != 0 and fallback and engine == "edge":
        print("[build] edge-tts failed; falling back to SAPI (Windows voices)")
        rc = run("sapi")
    if rc == 0:
        rc = subprocess.call([sys.executable, str(TOOL), "--verify", "--lang", "all"], cwd=str(REPO_ROOT))
    return rc
