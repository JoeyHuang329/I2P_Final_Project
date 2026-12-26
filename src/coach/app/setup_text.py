"""架機檢核的「人話」說明（v1 包 C）：每一格顯示原因＋實際數值＋合格範圍＋看不到的關節。

    from coach.app.setup_text import describe
    describe(check)   # e.g. "too dark · brightness 38, needs >= 45"

overlay（OpenCV 視窗）、網頁、tools/setup_doctor.py 共用，文字全部在 i18n。
"""

from __future__ import annotations

from coach import i18n

SIDES = ("left", "right")


def joint_text(name: str) -> str:
    for s in SIDES:
        if name.endswith("_" + s):
            return i18n.t(f"joint.side.{s}") + i18n.t(f"joint.{name[: -len(s) - 1]}")
    return i18n.t(f"joint.{name}")


def value_text(c) -> str:
    if c.value is None or c.lim is None:
        return ""
    lo, hi = c.lim
    try:
        return i18n.t(f"check.show.{c.name}", v=c.value, lo=lo, hi=hi)
    except (KeyError, ValueError, IndexError):
        return ""


def describe(c) -> str:
    parts = []
    if c.reason:
        parts.append(i18n.t(f"reason.{c.reason}"))
    if c.joints:
        key = "check.show.hidden" if c.reason == "joints_not_visible" else "check.show.outside"
        parts.append(i18n.t(key, joints=i18n.t("joint.sep").join(joint_text(j) for j in c.joints)))
    v = value_text(c)
    if v and c.name != "full_body":
        parts.append(v)
    return " · ".join(parts)
