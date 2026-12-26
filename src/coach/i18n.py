"""雙語（zh_TW / en）：畫面字串與語音提示文字（W3 T3.3）。

    from coach import i18n
    i18n.set_lang("en")
    i18n.t("setup.title")                  # 畫面字串：i18n/<lang>.yaml
    i18n.cue_text("cue_pl_sag")            # 語音提示文字：knowledge/cues/<lang>.yaml

* 執行中可切換（live 視窗按 l）；音訊快取也依語言分資料夾，一起切換。
* 找不到 key：先退回英文，再退回 key 本身（畫面上看到 key 就知道漏翻譯，而不是當機）。
* src/ 內禁止中文字串字面量（tests/test_contracts.py）——所有中文都在 YAML。
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from pathlib import Path

import yaml

from coach.core.paths import REPO_ROOT

LANGS = ("zh_TW", "en")
I18N_DIR = REPO_ROOT / "i18n"
CUES_DIR = REPO_ROOT / "knowledge" / "cues"
_state = {"lang": "zh_TW"}


class Own:
    """一位玩家的語言（v4 HUB1）。同一位玩家的引擎、課表、網頁請求都跟著同一個物件，換語言時一起換。"""

    def __init__(self, lang: str):
        self.lang = _known(lang)


_only_here: ContextVar[str | Own | None] = ContextVar("coach_lang_only_here", default=None)


@cache
def strings(lang: str) -> dict[str, str]:
    return yaml.safe_load((I18N_DIR / f"{lang}.yaml").read_text(encoding="utf-8")) or {}


@cache
def cues(lang: str) -> dict[str, dict]:
    data = yaml.safe_load((CUES_DIR / f"{lang}.yaml").read_text(encoding="utf-8")) or {}
    return data.get("cues", {})


def _known(lang: str) -> str:
    if lang not in LANGS:
        raise ValueError(f"unknown language '{lang}' (known: {LANGS})")
    return lang


def set_lang(lang: str) -> None:
    _state["lang"] = _known(lang)


def get_lang() -> str:
    here = _only_here.get()
    return _state["lang"] if here is None else here.lang if isinstance(here, Own) else here


def follow(own: Own | None) -> None:
    """這個執行緒從現在起跟著某位玩家的語言。新執行緒不會繼承 ContextVar，要在自己裡面呼叫。"""
    _only_here.set(own)


@contextmanager
def using(lang: str | Own):
    """只有這個區塊（而且只有目前的執行緒／工作）用另一種語言，其他地方不受影響。"""
    token = _only_here.set(lang if isinstance(lang, Own) else _known(lang))
    try:
        yield
    finally:
        _only_here.reset(token)


def toggle() -> str:
    set_lang(LANGS[(LANGS.index(get_lang()) + 1) % len(LANGS)])
    return get_lang()


def t(key: str, lang: str | None = None, **kw) -> str:
    lang = lang or get_lang()
    s = strings(lang).get(key) or strings("en").get(key) or key
    try:
        return s.format(**kw) if kw else s
    except (KeyError, IndexError, ValueError):
        return s


def reason(code: str, exercise: str | None = None) -> str:
    """原因的短名稱；同一個原因碼在某個動作有更清楚的說法時用那一句。"""
    special = f"reason.{code}.{exercise}"
    return t(special if special in strings("en") else f"reason.{code}")


def cue_text(cue_id: str, lang: str | None = None, **kw) -> str:
    lang = lang or get_lang()
    c = cues(lang).get(cue_id) or cues("en").get(cue_id)
    if c is None:
        return cue_id
    s = c["text"]
    return s.format(**kw) if kw else s


def reflex_cue_ids(lang: str = "zh_TW") -> list[str]:
    return sorted(k for k, v in cues(lang).items() if v.get("track") == "reflex")


def placeholders(s: str) -> set[str]:
    import re

    return set(re.findall(r"\{(\w+)", s))


def files() -> dict[str, Path]:
    return {f"i18n/{lg}": I18N_DIR / f"{lg}.yaml" for lg in LANGS} | \
        {f"cues/{lg}": CUES_DIR / f"{lg}.yaml" for lg in LANGS}
