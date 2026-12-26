"""Registry 的「明確 import 清單」——新增 backend / source 時在這裡加一行。

為什麼不放在各套件的 __init__.py（附錄B §2 的寫法）？
因為 perception ↔ source ↔ sim 互相引用型別，把註冊用的 import 放進 __init__ 會造成循環 import
（實際踩到：sim.rig → perception → tier1 → source → synthetic → sim.rig）。
集中在一個只被「組裝端」呼叫的函式裡，既保留「明確清單、不掃目錄」的精神，又沒有循環。
"""

from __future__ import annotations

_loaded = False


def load_all() -> None:
    global _loaded
    if _loaded:
        return
    # ── Tier-1 pose backends ──
    from coach.perception.tier1 import (  # noqa: F401
        mediapipe_backend,
        remote_backend,
        synthetic_backend,
    )

    # ── Frame sources（replay 模組同時註冊 source 與 backend）──
    from coach.source import camera, remote, replay, synthetic, video  # noqa: F401
    # W8: from coach.perception.tier1 import rtmpose_backend
    # W8: from coach.perception.tier2 import rtmw_backend
    _loaded = True
