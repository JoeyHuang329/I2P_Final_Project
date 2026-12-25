"""每位使用者的進步紀錄（docs/v4/E13 §3）：`players/<id>/progress.json`。

規則在 engine/standards.py；這裡負責存檔、「同一場」與「訓練日」。檔案壞掉或存不進去都不影響訓練：
讀不出來時把壞檔改名留底，從菜單的劑量重新開始。
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coach.core.config import ProgressCfg
from coach.engine import standards
from coach.recording.recorder import write_json_atomic

log = logging.getLogger("coach.progress")
REAL = ("camera", "remote")                      # 重播與合成示範不是使用者做的
KEEP = 50                                        # 每張卡留幾筆調整紀錄


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    at: str
    sid: str | None
    old: int
    new: int
    why: Literal["better", "low", "undo_low", "manual"]


class CardState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = Field(ge=1, le=1000)
    unit: Literal["reps", "seconds"]
    low_day: str | None = None                   # 上一個「不到七成」的訓練日
    good_day: str | None = None                  # 最近一次有做到七成的訓練日
    history: list[Change] = []


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_ver: Literal[1] = 1
    cards: dict[str, CardState] = {}


def player_dir(data_dir: Path, player: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", player):
        raise ValueError(f"bad player id {player!r}")
    return data_dir / "players" / player


class Progress:
    def __init__(self, data_dir: Path, player: str, rules: ProgressCfg):
        self.dir = player_dir(data_dir, player)
        self.path = self.dir / "progress.json"
        self.rules = rules
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> Data:
        try:
            return Data.model_validate_json(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return Data()
        except (OSError, ValidationError, UnicodeDecodeError) as e:
            log.warning("Ignoring unusable %s: %s", self.path, e)
            try:
                self.path.replace(self.path.with_name(f"progress_unreadable_{datetime.now():%Y%m%d_%H%M%S}.json"))
            except OSError:
                pass
            return Data()

    def _save(self) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.path, self._data.model_dump())
        except OSError:
            log.exception("could not save %s", self.path)

    # ─────────────── 查詢 ───────────────
    def standard(self, card: str) -> int | None:
        with self._lock:
            c = self._data.cards.get(card)
            return None if c is None else c.value

    def last_change(self, card: str) -> Change | None:
        with self._lock:
            c = self._data.cards.get(card)
            return c.history[-1] if c and c.history else None

    # ─────────────── 更新 ───────────────
    def ensure(self, card: str, unit: str, dose: int) -> int:
        """還沒有標準值就存成菜單的劑量；回傳現在的標準值。"""
        with self._lock:
            c = self._data.cards.get(card)
            if c is None:
                self._data.cards[card] = CardState(value=dose, unit=unit)
                self._save()
                return dose
            return c.value

    def _change(self, card: str, new: int, why: str, sid: str | None, now: datetime) -> dict:
        c = self._data.cards[card]
        ch = Change(at=now.astimezone().isoformat(timespec="seconds"), sid=sid, old=c.value, new=new, why=why)
        c.value, c.history = new, [*c.history, ch][-KEEP:]
        return {"old": ch.old, "new": ch.new, "why": why}

    def record(self, card: str, unit: str, summ: dict, dose: int, now: datetime | None = None) -> dict | None:
        """一組做完。回傳給結算頁的內容；不算數的組（重播、合成、跳過檢查、中斷）是 None。

        有目標的是課表裡的組：目標就是這一場開始時的標準，所以同一場做很多組也只會和它比，不會越調越高。
        """
        if summ.get("source") not in REAL or summ.get("interrupted") or summ.get("setup_skipped"):
            return None
        now = now or datetime.now()
        day, sid = now.date().isoformat(), summ.get("session_id")
        with self._lock:
            before = self.ensure(card, unit, dose)
            c = self._data.cards[card]
            planned = summ.get("target") is not None
            ref = int(summ["target"]["value"]) if planned else before
            valid, q = standards.result(summ, self.rules.ignore_last)
            change = None
            if not any(h.sid == sid and h.why != "manual" for h in c.history):
                new = standards.raised(ref, valid, q, unit, self.rules)
                if new is not None and new > c.value:
                    change = self._change(card, new, "better", sid, now)
                tried = summ.get("reps_attempted") or (summ.get("hold") or {}).get("total_s")
                change = self._days(c, card, day, valid, tried, ref, planned, sid, now) or change
                self._save()
            cap = self.rules.cap_hold_s if unit == "seconds" else self.rules.cap_reps
            return {"unit": unit, "standard": ref, "value": c.value, "valid": valid, "quality": round(q, 3),
                    "over": max(0, valid - ref), "change": change, "at_cap": c.value >= cap and valid >= cap}

    def _days(self, c: CardState, card, day, valid, tried, ref, planned, sid, now) -> dict | None:
        """訓練日的記錄：連續兩天都不到七成才往下調；當天後來做到了就還原。"""
        last = c.history[-1] if c.history else None
        lowered_today = last is not None and last.why == "low" and last.at[:10] == day
        if valid >= ref * self.rules.low_fraction:
            c.good_day = day
            if c.low_day == day:
                c.low_day = None
            return self._change(card, last.old, "undo_low", sid, now) if lowered_today else None
        if not planned or not tried or lowered_today or day in (c.good_day, c.low_day):
            return None                                  # 自由練習不會調低；同一天只記一次
        previous, c.low_day = c.low_day, day
        if previous is None or (c.good_day or "") > previous:
            return None
        new = standards.lowered(c.value, c.unit, self.rules)
        c.low_day = None                                 # 調過之後，要再連續兩天才會再調
        return None if new is None else self._change(card, new, "low", sid, now)

    def undo(self, card: str, sid: str, now: datetime | None = None) -> bool:
        """使用者把這一組造成的調整改回去。只能改回最近一次，而且重複按沒有作用。"""
        with self._lock:
            last = self.last_change(card)
            if last is None or last.sid != sid or last.why == "manual":
                return False
            self._change(card, last.old, "manual", sid, now or datetime.now())
            self._save()
            return True
