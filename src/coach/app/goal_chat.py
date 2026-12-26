"""聊天排菜單的規則（v4 L2；docs/v4/E03）。純邏輯：不連網路，也不需要語言模型。

    文字 ─► hear()   聽出部位、要避開什麼、時間、程度、器材
         ─► Chat     部位說得不夠清楚就回問；清楚了就 choose()
         ─► choose() 從動作卡選出菜單；練不到的部位照實說明

語言模型只能在 hear() 聽不出部位時幫忙聽（web/goal_chat_routes.py），而且只能從同一張表裡選。
選哪張卡、幾組幾下、休息多久，永遠由這裡的規則決定。
"""

from __future__ import annotations

import re
from functools import cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from coach.engine.standards import default_dose
from coach.kb.taxonomy import Taxonomy, load_taxonomy

MAX_ITEMS = 4                   # 一次最多幾個動作
MAX_FAMILY = 2                  # 同一類動作最多幾張
MAX_MESSAGES = 60
MAX_TEXT = 300
YES = "yes"                     # 「對，就是這個」按鈕
CEILING = {"beginner": 2, "regular": 3}
MINUTES = (15, 20, 30)
BODY = {"core", "back"}         # 腰痛說的多半是下背：核心與背一起避開


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Heard(Model):
    """從一句話聽出來的東西。targets 是 "region" 或 "region.option"。"""

    targets: list[str] = []
    skip: list[str] = []                    # 明說不想練
    avoid: list[str] = []
    sore: list[str] = []                    # 不舒服的部位
    minutes: Literal[15, 20, 30] | None = None
    days: Literal[2, 3] | None = None
    level: Literal["beginner", "regular"] | None = None
    mat: bool | None = None
    chair: bool | None = None
    urgent: bool = False
    everything: bool = False

    @property
    def settings(self) -> bool:
        return any(v is not None for v in (self.minutes, self.days, self.level, self.mat, self.chair)) or bool(self.avoid or self.sore or self.skip)


class Goal(Model):
    targets: list[str] = []
    avoid: list[str] = []
    sore: list[str] = []
    minutes: Literal[15, 20, 30] = 20
    days: Literal[2, 3] = 3
    level: Literal["beginner", "regular"] = "beginner"
    mat: bool = False
    chair: bool = False


class Pick(Model):
    card: str
    muscles: list[str] = []                 # 為什麼選它：主要練到使用者要的哪些肌群
    closest: bool = False                   # 練不到，只是最接近的替代


class Msg(Model):
    """存的是種類與參數，不是句子：切換語言時整段對話跟著換。"""

    k: str
    text: str = ""                          # 使用者打的字
    target: str = ""
    names: list[str] = []


# ─────────────── 聽 ───────────────
@cache
def taxonomy() -> Taxonomy:
    return load_taxonomy()


@cache
def _vocabulary() -> tuple[re.Pattern, dict[str, tuple[str, str]]]:
    tax, words = taxonomy(), {}
    for group, kind in ((tax.phrases, "phrase"), (tax.regions, "target"), (tax.avoid, "avoid")):
        for name, entry in group.items():
            for w in (entry if kind == "phrase" else entry.keywords).zh_TW + (entry if kind == "phrase" else entry.keywords).en:
                words[w.lower()] = (kind, name)
    for name, region in tax.regions.items():
        for o in region.clarify.options if region.clarify else []:
            for w in o.keywords.zh_TW + o.keywords.en if o.keywords else []:
                words[w.lower()] = ("target", f"{name}.{o.id}")
    longest = sorted(words, key=len, reverse=True)
    parts = [rf"\b{re.escape(w)}\b" if w.isascii() else re.escape(w) for w in longest]
    return re.compile("|".join(parts)), words


def _number(text: str, unit: str) -> int | None:
    words = taxonomy().phrases[unit]
    m = re.search(rf"(\d{{1,3}})\s*(?:{'|'.join(map(re.escape, words.zh_TW + words.en))})", text)
    return int(m[1]) if m else None


def hear(text: str) -> Heard:
    text = " ".join(text.replace("\u2019", "'").lower().split())
    pattern, words = _vocabulary()
    out, found = {"targets": [], "skip": [], "avoid": [], "sore": []}, Heard()
    for clause in re.split(r"[,.!?;\n\u3001\u3002\uff0c\uff01\uff1f\uff1b]|\u4f46|\bbut\b", text):
        negative, body, waiting = False, None, False       # body：這一句裡最近提到的部位
        for m in pattern.finditer(clause):
            kind, name = words[m[0]]
            if kind == "phrase":
                if name == "not":
                    negative = True
                elif name == "want":
                    negative = False
                elif name == "pain":                       # 「腿很痛」「pain in my leg」
                    if body is None:
                        waiting = True
                    else:
                        _hurts(out, body)
                elif name in ("mat", "chair"):
                    setattr(found, name, not negative)
                elif name in ("beginner", "regular"):
                    found.level = name
                elif name in ("urgent", "everything"):
                    setattr(found, name, True)
                elif name.startswith(("minutes_", "days_")):
                    field, n = name.split("_")
                    setattr(found, field, int(n))
                continue
            body = (kind, name)
            out["avoid" if kind == "avoid" else "skip" if negative else "targets"].append(name)
            if waiting:
                waiting = False
                _hurts(out, body)
    n, d = _number(text, "minute"), _number(text, "day")
    if n:
        found.minutes = min(MINUTES, key=lambda x: (abs(x - n), x))
    if d:
        found.days = 2 if d <= 2 else 3
    for k, v in out.items():
        setattr(found, k, list(dict.fromkeys(v)))
    found.targets = [t for t in found.targets if t not in found.skip]
    found.urgent = found.urgent or any(s.split(".")[0] == "chest" for s in found.sore)      # 胸口痛不當成肌肉痠痛
    return found


def _hurts(out: dict, body: tuple[str, str]) -> None:
    kind, name = body
    if kind == "avoid":                                     # 膝蓋、手腕有自己的規則
        return
    for key in ("targets", "skip"):
        if name in out[key]:
            out[key].remove(name)
    out["sore"].append(name)


# ─────────────── 選 ───────────────
def split(target: str) -> tuple[str, str]:
    region, _, option = target.partition(".")
    return region, option


def known(target: str) -> bool:
    region, option = split(target)
    r = taxonomy().regions.get(region)
    return r is not None and (not option or (r.clarify is not None and any(o.id == option for o in r.clarify.options)))


def _entry(target: str):
    region, option = split(target)
    r = taxonomy().regions[region]
    return next(o for o in r.clarify.options if o.id == option) if option else r


def muscles_of(target: str) -> list[str]:
    e = _entry(target)
    if e.muscles:
        return list(e.muscles)
    return list(dict.fromkeys(m for o in e.clarify.options for m in o.muscles))


def needs_question(target: str) -> bool:
    region, option = split(target)
    return not option and taxonomy().regions[region].clarify is not None


def _trains(spec, role: str | None = None) -> set[str]:
    return {m["id"] for m in spec.muscles if role is None or m["role"] == role}


def blocked(goal: Goal, spec) -> bool:
    """因為不舒服或不想跳而避開。"""
    for a in goal.avoid:
        rule = taxonomy().avoid[a]
        if spec.exercise in rule.exclude_exercises or spec.id in rule.exclude_cards:
            return True
    sore = set()
    for s in goal.sore:
        for region in BODY if split(s)[0] in BODY else {split(s)[0]}:
            sore |= set(muscles_of(region if region in BODY else s))
    return bool(sore & _trains(spec))


def _why_not(goal: Goal, spec, exclude) -> str | None:
    """這張卡現在不能排的原因；None = 可以。"""
    if not spec.mvp or spec.id in exclude:
        return "testing"
    if blocked(goal, spec):
        return "avoided"
    if spec.difficulty > CEILING[goal.level]:
        return "harder"
    have = {"wall"} | ({"mat"} if goal.mat else set()) | ({"chair"} if goal.chair else set())
    return None if set(spec.equipment) <= have else "equipment"


def usable(goal: Goal, cat, exclude) -> list:
    """可以排進菜單的卡：依程度由合適到不合適。有經驗的人先給標準動作，初學者先給最容易的。"""
    cards = [c for c in cat.values() if _why_not(goal, c, exclude) is None]
    return sorted(cards, key=lambda c: (goal.level == "regular" and c.axis != "base", c.difficulty, c.id))


def dose(goal: Goal, spec) -> dict:
    """幾組幾下、休息多久：和「每週訓練計畫」同一套規則。"""
    seconds = spec.exercise == "plank"
    return {"card": spec.id, "sets": 1 if goal.minutes == 15 else 2, "target": default_dose(spec.exercise, goal.level),
            "unit": "seconds" if seconds else "reps", "rest_s": 90 if goal.level == "beginner" else 60, "bonus": not seconds}


def choose(goal: Goal, cat, exclude) -> tuple[list[Pick], list[Msg]]:
    """(菜單, 要照實說明的事)。"""
    cards, notes, wanted, picks = usable(goal, cat, exclude), [], [], []
    for t in goal.targets:
        muscles, unsupported = muscles_of(t), _entry(t).unsupported
        if not unsupported and any(set(muscles) & _trains(c, "primary") for c in cards):
            wanted += [m for m in muscles if m not in wanted]
            continue
        main = [(c, _why_not(goal, c, exclude)) for c in cat.values() if set(muscles) & _trains(c, "primary")]
        near = [c for c in cards if c.id in unsupported.closest] if unsupported else [c for c in cards if set(muscles) & _trains(c)]
        why = "unsupported" if unsupported else next((w for w in ("equipment", "harder", "avoided", "testing") if any(x == w for _, x in main)), "avoided")
        notes.append(Msg(k=f"note.{why}", target=t, names=[c.id for c, x in main if x == why][:2] if why in ("equipment", "harder") else []))
        if near:
            picks.append(Pick(card=near[0].id, closest=True))
            notes.append(Msg(k="note.closest", target=t, names=[near[0].id]))
    left = list(wanted)
    picks = list({p.card: p for p in picks}.values())
    while len(picks) < MAX_ITEMS:
        used = [cat[p.card].exercise for p in picks]
        rest = [c for c in cards if c.id not in {p.card for p in picks} and used.count(c.exercise) < MAX_FAMILY and set(wanted) & _trains(c, "primary")]
        if not rest or (not left and len(picks) >= (2 if goal.minutes == 15 else 3)):
            break
        best = max(rest, key=lambda c: (len(set(left) & _trains(c, "primary")), -used.count(c.exercise), -cards.index(c)))
        picks.append(Pick(card=best.id, muscles=[m for m in wanted if m in _trains(best, "primary")]))
        left = [m for m in left if m not in _trains(best, "primary")]
    order = {"squat": 0, "burpee": 1, "pushup": 2, "jack": 3, "leg_raise": 4, "plank": 5}
    return sorted(picks, key=lambda p: order.get(cat[p.card].exercise, 9)), notes


def swap(goal: Goal, picks: list[Pick], n: int, cat, exclude) -> bool:
    """換一張：練得到同一個肌群的下一張卡。沒有別的就回傳 False。"""
    cards, now = usable(goal, cat, exclude), picks[n]
    want = set(now.muscles) or _trains(cat[now.card], "primary")
    same = [c for c in cards if want & _trains(c, "primary") and (c.id == now.card or c.id not in {p.card for p in picks})]
    ids = sorted({c.id for c in same} | {now.card})
    if len(ids) < 2:
        return False
    card = ids[(ids.index(now.card) + 1) % len(ids)]
    wanted = [m for t in goal.targets for m in muscles_of(t)]
    picks[n] = Pick(card=card, muscles=[m for m in dict.fromkeys(wanted) if m in _trains(cat[card], "primary")])
    return True


# ─────────────── 對話 ───────────────
class Chat(Model):
    v: Literal[1] = 1
    id: str
    goal: Goal = Field(default_factory=Goal)
    ask: list[str] = []                     # 還要回問的部位，依序
    messages: list[Msg] = [Msg(k="hello")]
    picks: list[Pick] = []

    def add(self, k: str, **kw) -> None:
        self.messages = [*self.messages, Msg(k=k, **kw)][-MAX_MESSAGES:]

    def say(self, text: str, heard: Heard, cat, exclude, guessed: bool = False) -> None:
        """使用者打了一句話。guessed：規則聽不懂，是語言模型猜的；部位要先問過使用者才算數。"""
        self.add("user", text=text)
        if guessed:
            if heard.avoid:                 # 避開是保守的，先記著
                self.goal.avoid = list(dict.fromkeys(self.goal.avoid + heard.avoid))
                self.add("avoiding", names=heard.avoid)
            self.ask, self.picks = [], []
            self.add("guess" if heard.targets else "which" if heard.avoid else "unclear", names=heard.targets)
            return
        if heard.urgent:                    # 不排菜單，也不接著問
            self.ask, self.picks = [], []
            self.add("urgent")
            return
        g = self.goal
        region = self.ask[0] if self.ask else None
        if region and heard.everything and not heard.targets:
            whole = next((o.id for o in taxonomy().regions[region].clarify.options if o.id in ("both", "all")), None)
            if whole:
                heard = heard.model_copy(update={"targets": [f"{region}.{whole}"]})
        answered = region and any(split(t) == (region, split(t)[1]) and split(t)[1] for t in heard.targets)
        for f in ("minutes", "days", "level", "mat", "chair"):
            if getattr(heard, f) is not None:
                setattr(g, f, getattr(heard, f))
        for f in ("avoid", "sore"):
            setattr(g, f, list(dict.fromkeys(getattr(g, f) + getattr(heard, f))))
        gone = set(heard.skip) | set(heard.sore)
        g.targets = [t for t in g.targets if t not in gone and split(t)[0] not in gone]
        self.ask = [r for r in self.ask if r not in gone]
        if heard.targets:
            if not answered:                # 新的要求取代舊的；避開什麼、時間、器材保留
                g.targets, self.ask = [], []
            for t in heard.targets:
                self._want(t)
        elif not heard.settings:
            self.add("unclear")
            return
        if heard.sore or heard.avoid:
            self.add("avoiding", names=heard.avoid + heard.sore)
        self._go_on(cat, exclude)

    def answer(self, region: str, option: str, cat, exclude) -> bool:
        """按了回問的按鈕；region 是空的代表直接選部位。過期的按鈕不理會。"""
        if region:
            if self.ask[:1] != [region] or not known(f"{region}.{option}") or not option:
                return False
            target = f"{region}.{option}"
        elif option == YES:
            last = self.messages[-1]
            if last.k != "guess":
                return False
            self.goal.targets, self.ask = [], []
            self.add("yes")
            for t in last.names:
                self._want(t)
            self._go_on(cat, exclude)
            return True
        else:
            if option not in taxonomy().regions:
                return False
            target, self.goal.targets, self.ask = option, [], []
        self.add("picked", target=target)
        self._want(target)
        self._go_on(cat, exclude)
        return True

    def _want(self, target: str) -> None:
        region = split(target)[0]
        if needs_question(target):
            if region not in self.ask and not any(split(t)[0] == region for t in self.goal.targets):
                self.ask = [*self.ask, region]
            return
        self.ask = [r for r in self.ask if r != region]
        if target not in self.goal.targets:
            self.goal.targets = [*self.goal.targets, target]

    def _go_on(self, cat, exclude) -> None:
        self.picks = []
        if self.ask:
            self.add("ask", target=self.ask[0])
        elif self.goal.targets:
            self.menu(cat, exclude)
        else:
            self.add("which")

    def menu(self, cat, exclude) -> None:
        self.picks, notes = choose(self.goal, cat, exclude)
        for n in notes:
            self.add(n.k, target=n.target, names=n.names)
        self.add("menu" if self.picks else "nothing")
