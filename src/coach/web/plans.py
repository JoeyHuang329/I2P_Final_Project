"""本週計畫（v4 A1；docs/v4/E05 §1）：存成一個檔案，首頁顯示今天要練什麼。

計畫由 /api/workout-plan 產生（之後 E03 的聊天也會產生），使用者按「設為本週計畫」才存檔。
每週重複，直到換成另一份。整場自動執行是 A2 的事；這裡只負責「存」與「今天是哪幾項」。
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coach import i18n
from coach.recording.recorder import write_json_atomic
from coach.web.workout_plan import DAY_NAMES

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
    for item in (i for d in plan.days for i in d.items):
        if item.card not in cat:
            return f"unknown card {item.card}"
        if (item.unit == "seconds") != (cat[item.card].exercise == "plank"):
            return f"wrong unit for {item.card}"
    return None


def path_of(svc) -> Path:
    return svc.data_dir / "plans" / "active.json"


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
    """今天的菜單；今天不練就給下一個訓練日。"""
    by_day = {d.weekday: d.items for d in plan.days}
    ahead = next(n for n in range(7) if DAY_NAMES[(now.weekday() + n) % 7] in by_day)
    name = DAY_NAMES[(now.weekday() + ahead) % 7]
    lang = i18n.get_lang()
    items = by_day[name]
    return {"is_today": ahead == 0, "day": i18n.t(f"planner.day.{name}"), "minutes": minutes(items, cat),
            "items": [{"card": i.card, "name": cat[i.card].names.get(lang) or cat[i.card].names.get("en") or i.card,
                       "dose": i18n.t(f"today.dose.{i.unit}", sets=i.sets, target=i.target, rest=i.rest_s)}
                      for i in items]}


def home_context(svc, cat, now: datetime | None = None) -> dict | None:
    """首頁「今天」區塊；功能關閉時為 None。"""
    if not svc.cfg.features.plan_runner:
        return None
    plan, broken = load(svc, cat)
    return {"broken": broken, "plan": today(plan, cat, now or datetime.now()) if plan else None}


@router.post("/api/plan/activate")
def activate(request: Request, new: NewPlan):
    from coach.web.routes import catalog
    svc = request.app.state.service
    if not svc.cfg.features.plan_runner:
        raise HTTPException(404)
    if request.headers.get("x-coach-plan") != "1":
        raise HTTPException(403)
    bad = problem(new, catalog())
    if bad:
        raise HTTPException(422, bad)
    now = datetime.now().astimezone()
    plan = Plan(id=now.strftime("%Y%m%d_%H%M%S"), created=now.isoformat(timespec="seconds"), **new.model_dump())
    path_of(svc).parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(path_of(svc), plan.model_dump())
    return {"id": plan.id}
