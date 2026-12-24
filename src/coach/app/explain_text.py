"""Finding → 一句話（文字全部在 i18n 的 explain.*）。與 setup_text.py 同一個做法。"""

from __future__ import annotations

from coach import i18n
from coach.app.setup_text import joint_text
from coach.engine.explain import NEEDED_JOINTS, Finding


def describe(f: Finding | dict) -> str:
    """f 可以是 Finding，或從 events.jsonl 讀回來的 dict。沒有量到值時退回原因名稱。"""
    d = f if isinstance(f, dict) else f.__dict__
    if d["measured"] is None and "{" in i18n.t(d["text_key"]):
        return i18n.t(f"reason.{d['code']}")
    kw = {} if d["measured"] is None else {
        "measured": d["measured"], "limit": d["limit"], "gap": abs(d["delta"]),
        "joint": joint_text(d["joint"]) if d["joint"] else ""}
    return i18n.t(d["text_key"], **kw)


def tracking_hint(exercise: str) -> str:
    joints = i18n.t("joint.sep").join(joint_text(j) for j in NEEDED_JOINTS[exercise])
    return i18n.t("web.extension.tracking_hint", joints=joints)
