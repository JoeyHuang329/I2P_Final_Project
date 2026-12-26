"""本週計畫（v4 A1；docs/v4/E05 §1）：存成一個檔案，首頁顯示今天要練什麼。

計畫由 /api/workout-plan 產生（之後 E03 的聊天也會產生），使用者按「設為本週計畫」才存檔。
每週重複，直到換成另一份。整場執行（v4 A2）的流程在 plan_runner.py；這裡是存檔、「今天是哪幾項」與網頁路由。
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coach import i18n
from coach.engine.standards import default_dose
from coach.recording.recorder import write_json_atomic
from coach.web.gate import check_source, go, needs, runner_for, svc_for
from coach.web.workout_plan import DAY_NAMES, plannable

router = APIRouter()
log = logging.getLogger(__name__)
SETUP_S = 25          # 估時間用：每組走到定位、通過架機檢核大約要多久
REP_S = 3.0           # 估時間用：卡片沒有示範週期時，一下幾秒


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    card: str
    sets: int = Field(ge=1, le=5)
    target: int = Field(ge=1, le=100)
    unit: Literal["reps", "seconds"]
    rest_s: int = Field(ge=0, le=600)
    bonus: bool = False


class Day(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    weekday: Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    items: list[Item] = Field(min_length=1, max_length=8)


class NewPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: Literal["rules", "ai", "chat"]
    days: list[Day] = Field(min_length=1, max_length=7)


class Plan(NewPlan):
    id: str
    created: str


def problem(plan: NewPlan, cat) -> str | None:
    """欄位都合法之後，還要對得上動作卡。"""
    days = [d.weekday for d in plan.days]
    if len(days) != len(set(days)):
        return "duplicate weekday"
    return next(filter(None, (item_problem(i, cat) for d in plan.days for i in d.items)), None)


def item_problem(item: Item, cat) -> str | None:
    if item.card not in cat:
        return f"unknown card {item.card}"
    if (item.unit == "seconds") != (cat[item.card].exercise == "plank"):
        return f"wrong unit for {item.card}"
    return None


def card_name(cat, card: str) -> str:
    names = cat[card].names
    return names.get(i18n.get_lang()) or names.get("en") or card


def path_of(svc) -> Path:
    return svc.plans_dir / "active.json"


def store(svc, new: NewPlan) -> Plan:
    """設為本週計畫。"""
    now = datetime.now().astimezone()
    plan = Plan(id=now.strftime("%Y%m%d_%H%M%S"), created=now.isoformat(timespec="seconds"), **new.model_dump())
    path_of(svc).parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(path_of(svc), plan.model_dump())
    return plan


def load(svc, cat) -> tuple[Plan | None, bool]:
    """(計畫, 檔案是否壞掉)。讀不出來時當作沒有計畫，首頁照常打開。"""
    p = path_of(svc)
    if not p.is_file():
        return None, False
    try:
        plan = Plan.model_validate_json(p.read_text(encoding="utf-8"))
        bad = problem(plan, cat)
    except (OSError, ValidationError, UnicodeDecodeError) as e:
        bad = str(e)
    if bad:
        log.warning("Ignoring unusable weekly plan: %s", bad)
        return None, True
    return plan, False


def minutes(items: list[Item], cat) -> int:
    sets = sum(i.sets for i in items)
    work = sum(i.sets * (i.target if i.unit == "seconds"
                         else i.target * float(cat[i.card].demo.get("period_s") or REP_S)) for i in items)
    rest = sum(i.sets * i.rest_s for i in items) - items[-1].rest_s        # 最後一組之後不用等
    return max(1, round((work + rest + sets * SETUP_S) / 60))


def today(plan: Plan, cat, now: datetime) -> dict:
    """每個訓練日的菜單，從今天起依序排列；第一個就是今天，或下一個訓練日。"""
    by_day = {d.weekday: d.items for d in plan.days}
    order = [DAY_NAMES[(now.weekday() + n) % 7] for n in range(7)]
    days = [{"weekday": name, "day": i18n.t(f"planner.day.{name}"), "minutes": minutes(by_day[name], cat),
             "items": [{"card": i.card, "name": card_name(cat, i.card),
                        "dose": i18n.t(f"today.dose.{i.unit}", sets=i.sets, target=i.target, rest=i.rest_s)}
                       for i in by_day[name]]} for name in order if name in by_day]
    return days[0] | {"is_today": days[0]["weekday"] == order[0], "days": days}


def with_standards(svc, items: list[Item]) -> list[Item]:
    """PG1：每項的目標換成這位使用者的標準值；還沒有的照菜單。功能關閉時原樣回傳。"""
    if svc.progress is None:
        return items
    return [i if (v := svc.progress.standard(i.card)) is None else i.model_copy(update={"target": min(v, 100)}) for i in items]


def dose_for(svc, cat):
    """還沒有標準值時，這張卡的起點：本週計畫裡的劑量，沒有就用初學者的劑量。"""
    def dose(card: str, exercise: str) -> int:
        plan, _ = load(svc, cat())
        return next((i.target for d in (plan.days if plan else []) for i in d.items if i.card == card),
                    default_dose(exercise, "beginner"))
    return dose


def home_context(svc, cat, runner, now: datetime | None = None) -> dict | None:
    """首頁「今天」區塊；功能關閉時為 None。有一場還沒做完時，先處理那一場。"""
    if runner is None:
        return None
    plan, broken = load(svc, cat)
    if plan:
        plan = plan.model_copy(update={"days": [d.model_copy(update={"items": with_standards(svc, d.items)}) for d in plan.days]})
    exclude = svc.cfg.web.plan_exclude
    testing = sorted({i.card for d in plan.days for i in d.items if i.card in exclude}) if plan else []
    return {"broken": broken, "testing": [card_name(cat, c) for c in testing], "plan": today(plan, cat, now or datetime.now()) if plan else None,
            "run": runner.snapshot() if runner.unfinished else None}


# ─────────────── 整場執行（v4 A2）───────────────
def _runner(request: Request):
    runner = runner_for(request)
    if runner is None:
        raise HTTPException(404)
    return runner


def here(request: Request) -> RedirectResponse:
    """現在該看哪一頁。做組時看即時畫面，其他時候看休息／結果頁。"""
    runner = runner_for(request)
    training = svc_for(request).running if runner is None or not runner.running else runner.run.phase == "set"
    return RedirectResponse(go(request, "/live" if training else "/rest"), status_code=303)


@router.get("/rest", response_class=HTMLResponse)
def rest_page(request: Request):
    from coach.web.routes import catalog, render
    runner = _runner(request)
    if runner.run is None:
        return RedirectResponse("/", status_code=303)
    if runner.running and runner.run.phase == "set":
        return RedirectResponse("/live", status_code=303)
    svc = svc_for(request)
    return render(request, "rest.html", p=runner.snapshot(), results=runner.results(),
                  xp=run_xp_view(svc, catalog(), runner.run) if runner.run.phase == "done" else None,
                  whole=run_summary(svc, catalog(), runner.run) if runner.run.phase == "done" else None)


@router.post("/api/plan/start")
def start_plan(request: Request, weekday: str = Form(...), source: str = Form("camera")):
    from coach.web.routes import catalog
    runner, svc = _runner(request), svc_for(request)
    if source not in ("camera", "synthetic", "remote"):
        raise HTTPException(400, "bad source")
    check_source(request, source)
    if source == "remote" and not svc.cfg.features.phone_camera:
        raise HTTPException(400, "features.phone_camera is off")
    plan, _ = load(svc, catalog())
    items = next((d.items for d in plan.days if d.weekday == weekday), None) if plan else None
    if items is None:
        return RedirectResponse("/", status_code=303)          # 計畫在別的分頁換掉了
    if svc.progress is not None and not runner.unfinished:
        for i in items:                                        # 第一次做的卡：菜單的劑量就是標準值
            svc.progress.ensure(i.card, i.unit, i.target)
    runner.start(plan.id, weekday, with_standards(svc, items), source)
    return here(request)


@router.post("/api/plan/resume")
def resume_plan(request: Request):
    _runner(request).resume()
    return here(request)


@router.post("/api/plan/skip-rest")
def skip_rest(request: Request, step: int = Form(...)):
    _runner(request).skip_rest(step)
    return here(request)


@router.post("/api/plan/stop-set")
def stop_set(request: Request, step: int = Form(...)):
    _runner(request).stop_set(step)
    return here(request)


@router.post("/api/plan/end")
def end_plan(request: Request):
    _runner(request).end()
    return RedirectResponse("/rest", status_code=303)


@router.post("/api/plan/activate")
def activate(request: Request, new: NewPlan):
    from coach.web.routes import catalog
    svc = svc_for(request)
    if not svc.cfg.features.plan_runner:
        raise HTTPException(404)
    if request.headers.get("x-coach-plan") != "1":
        raise HTTPException(403)
    bad = problem(new, catalog())
    if bad:
        raise HTTPException(422, bad)
    return {"id": store(svc, new).id}


@router.post("/api/progress/undo", dependencies=needs("standards"))
def undo_standard(request: Request, card: str = Form(...), sid: str = Form(...)):
    """結算頁的「改回」：只能把這一組造成的調整改回去。"""
    svc = svc_for(request)
    svc.progress.undo(card, sid)
    return RedirectResponse(f"/summary/{quote(sid, safe='')}", status_code=303)


def progress_view(svc, cat, s: dict, sid: str) -> dict | None:
    """結算頁的「標準值」區塊；文字在這裡翻好。"""
    p = s.get("progress")
    if svc.progress is None or not p or s.get("variation") not in cat:
        return None
    card, change = s["variation"], p["change"]
    name, now = card_name(cat, card), svc.progress.last_change(card)
    out = {"card": card, "over": i18n.t(f"progress.over.{p['unit']}", n=p["over"]) if p["over"] else "",
           "line": i18n.t(f"progress.{'same' if change is None else change['why']}.{p['unit']}", name=name, old=change and change["old"],
                          new=change["new"] if change else p["value"]),
           "undone": bool(change and now and now.sid == sid and now.why == "manual"),
           "can_undo": bool(change and now and now.sid == sid and now.why != "manual"), "harder": None}
    if p["at_cap"]:
        spec = cat[card]
        more = sorted((c for c in plannable(cat, svc.cfg.web.plan_exclude).values()
                       if c.exercise == spec.exercise and c.difficulty > spec.difficulty), key=lambda c: (c.difficulty, c.axis != "base", c.id))
        if more:
            out["harder"] = {"card": more[0].id, "text": i18n.t("progress.harder", name=card_name(cat, more[0].id))}
    return out


def _num(x: float) -> str:
    return f"{x:g}"


def xp_view(svc, s: dict) -> dict | None:
    """結算頁的 XP 明細。文字在這裡翻好；分數是做完那一刻記下的，重新整理不會變。"""
    x = s.get("xp")
    if svc.xp is None or not x:
        return None
    u = i18n.t(f"xp.unit.{x['unit']}")
    lines = [i18n.t("xp.base", n=min(x["valid"], x["standard"]), unit=u, per=_num(x["per_unit"]))]
    if x["over_units"]:
        lines.append(i18n.t("xp.over", n=x["over_units"], unit=u, per=_num(x["per_unit"]), factor=_num(svc.cfg.xp.over_factor)))
    if x.get("boss"):
        lines.append(i18n.t("xp.boss", n=x["boss"]))
    if x["daily_lost"]:
        lines.append(i18n.t("xp.daily", n=_num(x["daily_lost"])))
    return _gain(svc, x["xp"], x["level_before"], x["level"], lines)


def run_xp_view(svc, cat, run) -> dict | None:
    """整場做完的頁面：每一項的 XP 加總，以及整份做完的加成。"""
    if svc.xp is None:
        return None
    sets = [r for r in (svc.xp.get("set", s.sid) for s in run.sets if s.sid) if r]
    bonus = svc.xp.get("plan", run.id)
    if not sets:
        return None
    by_card: dict[str, int] = {}
    for r in sets:
        by_card[r["card"]] = by_card.get(r["card"], 0) + r["xp"]
    lines = [i18n.t("xp.card", name=card_name(cat, c), n=n) for c, n in by_card.items() if c in cat]
    if bonus:
        lines.append(i18n.t("xp.plan", n=bonus["xp"], factor=_num(svc.cfg.xp.plan_factor)))
    return _gain(svc, sum(by_card.values()) + (bonus["xp"] if bonus else 0), sets[0]["level_before"],
                 (bonus or sets[-1])["level"], lines)


def run_summary(svc, cat, run) -> dict | None:
    """整場摘要（A3；docs/v4/E05 §2.3）：每一項的目標與實際、超標、不計的原因、標準值的變化。文字在這裡翻好。"""
    if not svc.cfg.features.session_summary:
        return None
    from coach.web.review_routes import can_review
    items, over_all, done = [], 0, 0
    for n, it in enumerate(run.items):
        sets, reasons = [], Counter()
        spec = cat[it.card] if it.card in cat else None
        for r in (r for r in run.sets if r.item == n and r.end != "interrupted"):
            value = round(r.hold_s or 0) if it.unit == "seconds" else r.valid
            over = max(0, value - it.target)
            over_all, done = over_all + (over > 0), done + (r.end == "target")
            reasons.update(r.reasons)
            what = i18n.t(f"plan.result.{it.unit}", n=value, target=it.target)
            if it.unit == "reps":
                what += i18n.t("session.tried", n=r.attempted)
            sets.append({"n": i18n.t("plan.set_n", n=r.set + 1), "text": what, "over": i18n.t(f"plan.over.{it.unit}", n=over) if over else "",
                         "end": i18n.t(f"plan.end.{r.end}"), "ok": r.end == "target", "sid": r.sid, "review": bool(r.sid) and can_review(svc, r.sid)})
        left = it.sets - len(sets)
        items.append({"card": it.card, "name": card_name(cat, it.card) if spec else it.card, "sets": sets, "left": i18n.t("session.left", n=left) if left > 0 else "",
                      "reasons": i18n.t("joint.sep").join(i18n.t("plan.result.reason", n=k, reason=i18n.reason(c, spec.exercise if spec else None))
                                                          for c, k in reasons.most_common(2)),
                      "standard": _standard_line(svc, cat, run, it)})
    planned = sum(it.sets for it in run.items)
    lines = [i18n.t("session.done", n=done, total=planned)]
    if over_all:
        lines.append(i18n.t("session.over", n=over_all))
    try:
        minutes = max(1, round((datetime.fromisoformat(run.ended) - datetime.fromisoformat(run.created)).total_seconds() / 60))
        lines.append(i18n.t("session.minutes", n=minutes))
    except (TypeError, ValueError):                              # 沒有結束時間的舊檔
        pass
    return {"lines": lines, "items": items}


def _standard_line(svc, cat, run, it) -> str:
    """這一場有沒有改變這張卡的標準值。使用者改回去的就不說。"""
    sids = {r.sid for r in run.sets if r.sid and r.card == it.card}
    changes = [] if svc.progress is None or it.card not in cat else [c for c in svc.progress.changes(it.card) if c.sid in sids]
    if not changes or changes[-1].why == "manual" or changes[0].old == changes[-1].new:
        return ""
    return i18n.t(f"progress.{changes[-1].why}.{it.unit}", name=card_name(cat, it.card), old=changes[0].old, new=changes[-1].new)


def _gain(svc, gain: int, before: int, after: int, lines: list[str]) -> dict:
    now = svc.xp.level()
    return {"gain": gain, "lines": lines, "level_up": i18n.t("xp.level_up", n=after) if after > before else "",
            "total": i18n.t("xp.total", level=now["level"], total=now["total"], next=now["next"])}
