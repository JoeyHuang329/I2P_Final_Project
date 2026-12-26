"""「告訴教練你想練什麼」（v4 L2；docs/v4/E03）：頁面、按鈕，以及請本機語言模型幫忙聽。

語言模型只在規則聽不出部位時才問，而且回答只能是 goal_taxonomy.yaml 裡有的名稱。
沒有 Ollama、正在訓練、回答不合格時，就請使用者用按鈕選，整個流程照樣能完成。
對話存在本機的 chats/current.json（每位玩家各自一份），不會傳到網路上。
"""

from __future__ import annotations

import json
import logging
import threading
from contextlib import contextmanager
from datetime import datetime
from http.client import HTTPConnection
from http.client import HTTPException as ProtocolError
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError

from coach import i18n
from coach.app import goal_chat as gc
from coach.kb import load_muscles
from coach.recording.recorder import write_json_atomic
from coach.web import coach_analysis as ca
from coach.web import plans
from coach.web.gate import anyone_training, check_source, needs, runner_for, svc_for
from coach.web.workout_plan import DAY_INDEX, DAY_NAMES, InvalidPlan, _prose

router = APIRouter(dependencies=needs("goal_chat"))
log = logging.getLogger(__name__)
LLM_TIMEOUT_S = 60
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


# ─────────────── 存檔 ───────────────
def path_of(svc):
    return svc.plans_dir.parent / "chats" / "current.json"


def new_chat() -> gc.Chat:
    return gc.Chat(id=f"{datetime.now():%Y%m%d_%H%M%S_%f}")


def load(svc, cat) -> gc.Chat:
    """讀不出來，或裡面有現在已經沒有的動作、部位：重新開始。"""
    try:
        c = gc.Chat.model_validate_json(path_of(svc).read_text(encoding="utf-8"))
        msgs = all(not m.target or gc.known(m.target) for m in c.messages) and all(n in cat for m in c.messages if m.k.startswith("note.") for n in m.names)
        msgs = msgs and all(gc.known(n) for m in c.messages if m.k == "guess" for n in m.names)
        if (all(p.card in cat for p in c.picks) and all(map(gc.known, [*c.goal.targets, *c.goal.sore, *c.ask])) and msgs
                and set(c.goal.avoid) <= set(gc.taxonomy().avoid)):
            return c
        log.warning("starting a new chat: the saved one uses names that no longer exist")
    except FileNotFoundError:
        pass
    except (OSError, ValidationError, UnicodeDecodeError) as e:
        log.warning("starting a new chat: %s", e.__class__.__name__)
    return new_chat()


@contextmanager
def changing(svc, cat):
    """一次只處理一個動作；連按兩下時，第二下不做事（拿到 None）。"""
    key = str(path_of(svc))
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    if not lock.acquire(timeout=0.5):
        yield None
        return
    try:
        c = load(svc, cat)
        yield c
        p = path_of(svc)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(p, c.model_dump())
    finally:
        lock.release()


# ─────────────── 語言模型 ───────────────
def _schema() -> dict:
    tax = gc.taxonomy()
    targets = [r for r in tax.regions] + [f"{r}.{o.id}" for r, x in tax.regions.items() if x.clarify for o in x.clarify.options]
    def many(names):
        return {"type": "array", "items": {"type": "string", "enum": sorted(names)}, "maxItems": 6}
    props = {"targets": many(targets), "avoid": many(tax.avoid), "minutes": {"enum": [15, 20, 30, None]},
             "level": {"enum": ["beginner", "regular", None]}}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def parse(raw: bytes | str) -> gc.Heard:
    """合格才用；有任何一個不認得的名稱就整個不要。"""
    try:
        env = json.loads(raw)
        if env.get("done_reason") == "length" or env.get("done") is False:
            raise InvalidPlan("truncated")
        data = json.loads(env["message"]["content"])
        if not isinstance(data, dict) or set(data) != {"targets", "avoid", "minutes", "level"}:
            raise InvalidPlan("wrong fields")
        h = gc.Heard(**data)
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        raise InvalidPlan("not usable") from e
    if not all(map(gc.known, h.targets)) or not set(h.avoid) <= set(gc.taxonomy().avoid):
        raise InvalidPlan("unknown name")
    return h


def _chat(payload: dict) -> bytes:
    conn = HTTPConnection("127.0.0.1", 11434, timeout=LLM_TIMEOUT_S)
    try:
        conn.request("POST", "/api/chat", json.dumps(payload), {"Content-Type": "application/json"})
        r = conn.getresponse()
        if r.status != 200:
            raise ValueError("model unavailable")
        return r.read(65536)
    finally:
        conn.close()


def _ask_model(system: str, text: str, use, schema=None):
    """問兩次都不合格就放棄。"""
    payload = {"model": ca.DEFAULT_MODEL, "stream": False, "think": False, "keep_alive": 0, "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 256},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]} | ({"format": schema} if schema else {})
    for n in range(2):
        try:
            return use(_chat(payload))
        except InvalidPlan:
            if n:
                raise


def _with_model(request: Request, fn):
    """語言模型有空而且沒有人在訓練時才用；其他情況回傳 None，由規則接手。"""
    setup = getattr(request.app.state, "ai_setup", None)
    if not ca.busy.acquire(False):
        return None
    try:
        if anyone_training(request.app) or (setup is not None and setup.running):
            return None
        return fn()
    except (OSError, ProtocolError, ValueError, RuntimeError, TypeError, KeyError, AttributeError) as e:
        log.info("no help from the local model: %s", e.__class__.__name__)
        return None
    finally:
        ca.busy.release()


LISTEN = ("Read what a person wants from a bodyweight workout and fill in the schema. targets: body parts they want to train; use region.option only "
          "if they named that exact part. avoid: only if they mention that problem. minutes and level: null unless they said it. Never add body parts "
          "they did not mention. If they name none, return an empty list.")


def listen(request: Request, text: str) -> tuple[gc.Heard, bool]:
    """規則先聽；聽不出部位、也不是在改設定時，才請語言模型幫忙。第二個值：這是模型猜的，要先問使用者。"""
    h = gc.hear(text)
    if h.targets or h.settings or h.urgent or h.everything:
        return h, False
    more = _with_model(request, lambda: _ask_model(LISTEN, text, parse, _schema()))
    return (more, True) if more else (h, False)


def rephrase(request: Request, svc, text: str) -> str:
    """features.goal_chat_llm_rephrase：把回問說得自然一點。不合格就用原來的句子。"""
    if not svc.cfg.features.goal_chat_llm_rephrase:
        return ""
    zh = i18n.get_lang() == "zh_TW"
    system = (f"Rewrite this question from a friendly fitness coach in {'Traditional Chinese (Taiwan)' if zh else 'English'}. One short sentence, same meaning, "
              "no new facts, no numbers, no medical claims. Return only the sentence.")
    return _with_model(request, lambda: _ask_model(system, text, lambda raw: _prose(json.loads(raw)["message"]["content"], 160, zh))) or ""


# ─────────────── 頁面 ───────────────
def _target_name(target: str) -> str:
    lang, (region, option) = i18n.get_lang(), gc.split(target)
    r = gc.taxonomy().regions[region]
    return getattr(next(o for o in r.clarify.options if o.id == option) if option else r.names, lang)


def _avoid_name(name: str) -> str:
    tax = gc.taxonomy()
    return getattr(tax.avoid[name].names, i18n.get_lang()) if name in tax.avoid else i18n.t("chat.sore", part=_target_name(name))


def view(svc, cat, c: gc.Chat) -> dict:
    lang, tax, sep = i18n.get_lang(), gc.taxonomy(), i18n.t("joint.sep")
    rows = []
    for m in c.messages:
        who = "user" if m.k in ("user", "picked", "yes") else "coach"
        if m.k == "user":
            text = m.text
        elif m.k == "picked":
            text = _target_name(m.target)
        elif m.k == "ask":
            text = (m.names[0] if m.names and m.text == lang else "") or getattr(tax.regions[m.target].clarify.question, lang)
        elif m.k == "note.unsupported":
            region, option = gc.split(m.target)
            x = next(o for o in tax.regions[region].clarify.options if o.id == option) if option else tax.regions[region]
            text = getattr(x.unsupported.message, lang)
        elif m.k == "avoiding":
            text = i18n.t("chat.avoiding", names=sep.join(map(_avoid_name, m.names)))
        elif m.k == "guess":
            text = i18n.t("chat.guess", names=sep.join(map(_target_name, m.names)))
        elif m.k.startswith("note."):
            text = i18n.t(f"chat.{m.k}", part=_target_name(m.target), cards=sep.join(plans.card_name(cat, n) for n in m.names))
        else:
            text = i18n.t(f"chat.{m.k}")
        rows.append({"who": who, "text": text, "k": m.k})
    if c.ask:
        options = [{"region": c.ask[0], "id": o.id, "text": getattr(o, lang)} for o in tax.regions[c.ask[0]].clarify.options]
    elif rows[-1]["k"] in ("hello", "unclear", "which", "nothing", "guess"):
        yes = [{"region": "", "id": gc.YES, "text": i18n.t("chat.yes")}] if rows[-1]["k"] == "guess" else []
        options = yes + [{"region": "", "id": k, "text": getattr(r.names, lang)} for k, r in tax.regions.items()]
    else:
        options = []
    names, items = load_muscles(), items_of(c, cat)
    menu = [{"card": i.card, "name": plans.card_name(cat, i.card), "dose": i18n.t(f"today.dose.{i.unit}", sets=i.sets, target=i.target, rest=i.rest_s),
             "why": i18n.t("chat.why_closest") if p.closest else i18n.t("chat.why", names=sep.join(names[m][lang] for m in p.muscles))}
            for i, p in zip(plans.with_standards(svc, items), c.picks, strict=True)]
    return {"id": c.id, "rows": rows, "options": options, "menu": menu, "goal": c.goal, "minutes": plans.minutes(items, cat) if items else 0}


def items_of(c: gc.Chat, cat) -> list[plans.Item]:
    return [plans.Item(**gc.dose(c.goal, cat[p.card])) for p in c.picks]


def _parts(request: Request):
    from coach.web.routes import catalog
    svc = svc_for(request)
    return svc, catalog(), svc.cfg.web.plan_exclude


def _back() -> RedirectResponse:
    return RedirectResponse("/coach-chat#end", status_code=303)


@router.get("/coach-chat", response_class=HTMLResponse)
def page(request: Request, saved: bool = False, busy: bool = False):
    from coach.web.routes import render
    svc, cat, _ = _parts(request)
    return render(request, "goal_chat.html", c=view(svc, cat, load(svc, cat)), max_text=gc.MAX_TEXT, saved=saved, busy=busy, can_plan=runner_for(request) is not None)


@router.post("/api/chat/say")
def say(request: Request, text: str = Form("")):
    svc, cat, exclude = _parts(request)
    text = " ".join(text.split())[:gc.MAX_TEXT]
    if text:
        with changing(svc, cat) as c:
            if c is not None:
                heard, guessed = listen(request, text)
                c.say(text, heard, cat, exclude, guessed)
                _soften(request, svc, c)
    return _back()


def _soften(request: Request, svc, c: gc.Chat) -> None:
    last = c.messages[-1]
    if last.k == "ask":
        lang = i18n.get_lang()
        nicer = rephrase(request, svc, getattr(gc.taxonomy().regions[last.target].clarify.question, lang))
        if nicer:
            c.messages[-1] = last.model_copy(update={"names": [nicer], "text": lang})


@router.post("/api/chat/option")
def option(request: Request, option: str = Form(...), region: str = Form("")):
    svc, cat, exclude = _parts(request)
    with changing(svc, cat) as c:
        if c is not None and c.answer(region, option, cat, exclude):
            _soften(request, svc, c)
    return _back()


@router.post("/api/chat/adjust")
def adjust(request: Request, minutes: Annotated[int, Form()], level: Annotated[Literal["beginner", "regular"], Form()],
           mat: bool = Form(False), chair: bool = Form(False)):
    if minutes not in gc.MINUTES:
        raise HTTPException(422)
    svc, cat, exclude = _parts(request)
    with changing(svc, cat) as c:
        if c is not None and c.goal.targets and not c.ask:
            c.goal = c.goal.model_copy(update={"minutes": minutes, "level": level, "mat": mat, "chair": chair})
            c.add("adjusted")
            c.menu(cat, exclude)
    return _back()


@router.post("/api/chat/swap")
def swap(request: Request, n: int = Form(..., ge=0, le=20), card: str = Form(...)):
    svc, cat, exclude = _parts(request)
    with changing(svc, cat) as c:
        if c is not None and n < len(c.picks) and c.picks[n].card == card and not gc.swap(c.goal, c.picks, n, cat, exclude):
            c.add("no_other")
    return _back()


@router.post("/api/chat/new")
def restart(request: Request):
    svc, cat, _ = _parts(request)
    with changing(svc, cat) as c:
        if c is not None:
            fresh = new_chat()
            for f in type(c).model_fields:
                setattr(c, f, getattr(fresh, f))
    return RedirectResponse("/coach-chat", status_code=303)


@router.post("/api/chat/start")
def start(request: Request, source: Annotated[Literal["camera", "synthetic", "remote"], Form()] = "camera"):
    """就做這份菜單：和課表的「開始今天的訓練」走同一條路。"""
    svc, cat, _ = _parts(request)
    runner = runner_for(request)
    if runner is None:
        raise HTTPException(404)
    check_source(request, source)
    if source == "remote" and not svc.cfg.features.phone_camera:
        raise HTTPException(400, "features.phone_camera is off")
    c = load(svc, cat)
    items = items_of(c, cat)
    if not items:
        return _back()
    if runner.unfinished or svc.running:                         # 上一場還沒做完：回聊天頁說明，不能默默打開舊的那一場
        return RedirectResponse("/coach-chat?busy=1#end", status_code=303)
    if svc.progress is not None:
        for i in items:
            svc.progress.ensure(i.card, i.unit, i.target)
    runner.start(f"chat_{c.id}", DAY_NAMES[datetime.now().weekday()], plans.with_standards(svc, items), source)
    return plans.here(request)


@router.post("/api/chat/save")
def save(request: Request):
    svc, cat, _ = _parts(request)
    if runner_for(request) is None:
        raise HTTPException(404)
    c = load(svc, cat)
    items = items_of(c, cat)
    if items:
        plans.store(svc, plans.NewPlan(source="chat", days=[plans.Day(weekday=DAY_NAMES[n], items=items) for n in DAY_INDEX[c.goal.days]]))
    return RedirectResponse("/coach-chat?saved=1#end" if items else "/coach-chat", status_code=303)
