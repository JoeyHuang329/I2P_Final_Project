"""每位使用者的進步紀錄（docs/v4/E13 §3、§4）：`players/<id>/progress.json` 與 `xp.jsonl`。

規則在 engine/standards.py 與 engine/xp.py；這裡負責存檔、「同一場」、「訓練日」與不重複計算。
檔案壞掉或存不進去都不影響訓練：讀不出來時把壞檔改名留底，從菜單的劑量重新開始。

從錄檔重算（預設只算已經有 XP 的那些錄檔；舊錄檔多半是測試，要全部匯入才加 --all）：

    uv run python -m coach.progress rebuild --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coach.core.config import ProgressCfg, XpCfg
from coach.engine import standards
from coach.engine import xp as xp_rules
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

    def changes(self, card: str) -> list[Change]:
        with self._lock:
            c = self._data.cards.get(card)
            return list(c.history) if c else []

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


class XpLog:
    """`xp.jsonl`：一行一筆，只往後加。同一個 (kind, id) 只記一次，所以重新整理或重算都不會重複加。"""

    def __init__(self, data_dir: Path, player: str, rules: XpCfg):
        self.dir = player_dir(data_dir, player)
        self.path = self.dir / "xp.jsonl"
        self.rules = rules
        self._lock = threading.RLock()
        self._rows = self._load()

    def _load(self) -> list[dict]:
        out, seen = [], set()
        try:
            lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            return []
        except OSError as e:
            log.warning("could not read %s: %s", self.path, e)
            return []
        for line in lines:
            try:
                r = json.loads(line)
                key = (r["kind"], r["id"])
                r["xp"], r["day"] = int(r["xp"]), str(r["day"])
            except (ValueError, TypeError, KeyError):
                continue                             # 斷電時寫到一半的那一行
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def _add(self, row: dict) -> None:
        self._rows.append(row)
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with self.path.open("ab+") as f:
                if f.tell() > 0:
                    f.seek(-1, 2)
                    if f.read(1) != b"\n":           # 上一行只寫了一半：從新的一行開始
                        f.write(b"\n")
                f.write(json.dumps(row, ensure_ascii=False).encode() + b"\n")
        except OSError:
            log.exception("could not save %s", self.path)

    # ─────────────── 查詢 ───────────────
    def rows(self) -> list[dict]:
        with self._lock:
            return list(self._rows)

    @property
    def total(self) -> int:
        with self._lock:
            return sum(r["xp"] for r in self._rows)

    def level(self) -> dict:
        return xp_rules.level(self.total, self.rules)

    def get(self, kind: str, key: str) -> dict | None:
        with self._lock:
            return next((r for r in self._rows if r["kind"] == kind and r["id"] == key), None)

    # ─────────────── 加分 ───────────────
    def _new(self, kind: str, key: str, now: datetime | None, **fields) -> dict:
        now = now or datetime.now()
        before = self.level()["level"]
        row = {"kind": kind, "id": key, "at": now.astimezone().isoformat(timespec="seconds"),
               "day": now.date().isoformat(), "xp_ver": xp_rules.XP_VER} | fields
        row["level_before"], row["level"] = before, xp_rules.level(self.total + row["xp"], self.rules)["level"]
        self._add(row)
        return row

    def add_set(self, sid: str, card: str, family: str, result: dict, battle: dict | None = None,
                now: datetime | None = None) -> dict | None:
        """一組做完。result 是 Progress.record 的回傳值；None = 這一組不算數（重播、合成、跳過檢查、中斷）。"""
        if not sid or result is None:
            return None
        with self._lock:
            old = self.get("set", sid)
            if old is not None:
                return old
            day = (now or datetime.now()).date().isoformat()
            done = sum(r.get("valid", 0) for r in self._rows if r["kind"] == "set" and r["day"] == day and r.get("family") == family)
            x = xp_rules.set_xp(card, result["unit"], result["valid"], result["standard"], done, self.rules)
            boss = xp_rules.boss_xp(battle["defeated"], battle["hits"], self.rules) if battle and "defeated" in battle else 0
            return self._new("set", sid, now, **(x | {"card": card, "family": family, "boss": boss, "xp": x["xp"] + boss}))

    def add_plan(self, run_id: str, sids: list[str], now: datetime | None = None) -> dict | None:
        """整份菜單做完的加成；一場只給一次。"""
        with self._lock:
            old = self.get("plan", run_id)
            if old is not None:
                return old
            rows = [r for r in (self.get("set", s) for s in dict.fromkeys(sids)) if r]
            bonus = xp_rules.plan_bonus(sum(r["xp"] for r in rows), self.rules)
            return self._new("plan", run_id, now, xp=bonus, sets=[r["id"] for r in rows]) if rows else None

    def add_versus(self, match_id: str, won: bool, now: datetime | None = None) -> dict | None:
        """對戰獲勝 +10，一天最多 3 場；落敗不扣分，也不用記。"""
        with self._lock:
            old = self.get("versus", match_id)
            day = (now or datetime.now()).date().isoformat()
            wins = sum(r["kind"] == "versus" and r["day"] == day for r in self._rows)
            if old is not None or not won or wins >= self.rules.versus_daily:
                return old
            return self._new("versus", match_id, now, xp=self.rules.versus_win)


# ─────────────── 從錄檔重算 ───────────────
def rebuild(data_dir: Path, sessions: Path, player: str, cfg, everything: bool = False, dry_run: bool = False) -> dict:
    """依時間順序重算標準值與 XP。原本的檔案改名留底；手動改回的標準值不會保留。"""
    import tempfile

    from coach.catalog import load_catalog
    from coach.recording.insights import read_meta, read_reps

    old = XpLog(data_dir, player, cfg.xp)
    known, cards = {r["id"] for r in old.rows() if r["kind"] == "set"}, load_catalog()
    todo = []
    for d in sorted(sessions.iterdir()) if sessions.is_dir() else []:
        meta = read_meta(d) if d.is_dir() and not d.is_symlink() else None
        summ = (meta or {}).get("summary")
        if (not isinstance(summ, dict) or summ.get("variation") not in cards
                or (meta.get("session") or {}).get("subject_id") != player or not (everything or d.name in known)):
            continue
        when = datetime.fromisoformat(meta["recorded_at"]) if meta.get("recorded_at") else datetime.fromtimestamp(d.stat().st_mtime)
        todo.append((when.replace(tzinfo=None) if when.tzinfo is None else when.astimezone().replace(tzinfo=None),
                     summ | {"session_id": d.name, "reps": read_reps(d, meta)}))
    with tempfile.TemporaryDirectory() as tmp:
        progress, xp = Progress(Path(tmp), player, cfg.progress), XpLog(Path(tmp), player, cfg.xp)
        for when, s in sorted(todo, key=lambda x: x[0]):
            ex, target = s["exercise"], s.get("target")
            unit = "seconds" if ex == "plank" else "reps"
            dose = int(target["value"]) if target else standards.default_dose(ex, "beginner")
            xp.add_set(s["session_id"], s["variation"], ex, progress.record(s["variation"], unit, s, dose, when), s.get("battle"), when)
        for r in old.rows():                         # 整場加成重算；對戰照舊
            when = datetime.fromisoformat(r["at"]).astimezone().replace(tzinfo=None)
            if r["kind"] == "plan":
                xp.add_plan(r["id"], r.get("sets", []), when)
            elif r["kind"] == "versus":
                xp.add_versus(r["id"], True, when)
        out = {"sets": len(todo), "old_total": old.total, "new_total": xp.total, "level": xp.level()["level"],
               "standards": {c: v.value for c, v in progress._data.cards.items()}}
        if not dry_run:
            stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
            old.dir.mkdir(parents=True, exist_ok=True)
            for f in ("progress.json", "xp.jsonl"):
                if (old.dir / f).exists():
                    (old.dir / f).replace(old.dir / f"{Path(f).stem}_before_{stamp}{Path(f).suffix}")
                src = progress.dir / f
                if src.exists():
                    (old.dir / f).write_bytes(src.read_bytes())
    return out


def main(argv: list[str] | None = None) -> int:
    from coach.core.config import load_config
    from coach.core.paths import resolve_dir

    ap = argparse.ArgumentParser(prog="python -m coach.progress", description="Personal standards and XP.")
    ap.add_argument("command", choices=["rebuild"], help="recompute both from the recordings")
    ap.add_argument("--player", default=None, help="player id (default: session.subject_id)")
    ap.add_argument("--all", action="store_true", help="also import recordings that never gave XP (old tests!)")
    ap.add_argument("--dry-run", action="store_true", help="only show the result")
    a = ap.parse_args(argv)
    cfg = load_config()
    data = resolve_dir(cfg.paths.data_dir, "COACH_DATA_DIR")
    out = rebuild(data, data / cfg.recording.dir_name, a.player or cfg.session.subject_id, cfg, a.all, a.dry_run)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
