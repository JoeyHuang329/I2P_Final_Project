"""房間：輪流或同時的接力 Boss、限時賽、耐久賽（v4 RM1、RM2；docs/v4/E14 §3–§5）。

    輪流  lobby ─► ready（輪到某人，按開始）─► live（一組普通訓練）─► ready（下一位）… ─► done
    同時  lobby ─► gather（每個人都通過架機檢查）─► live（一起倒數、一起計分）─► done

* 比分在 app/match.py（純邏輯）；每一棒用那位玩家自己的引擎，所以歷史、標準值、XP 自然分開。
* 每次轉換都寫進 `rooms/<房間碼>.json`。live 時存的是這一棒開始「之前」的比分：
  重開伺服器或鏡頭出錯，就從這一棒重來，前面的成績都在。
* 對外（Tunnel）只有 `/join/<房間碼>`；建立、控制、大螢幕都只限本機（web/access.py）。
"""

from __future__ import annotations

import logging
import math
import re
import secrets
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coach import i18n
from coach.app.match import Match, Mode, Rules, Score
from coach.app.session import CueRequest
from coach.engine.set_control import CODE as LOW_PRIORITY
from coach.progress import REAL
from coach.recording.recorder import write_json_atomic
from coach.web import access
from coach.web.gate import may_use, needs, same_player_cookie
from coach.web.hub import MAX_NAME, EngineHub
from coach.web.phone_link import qr_png
from coach.web.plans import card_name
from coach.web.sse import mjpeg

log = logging.getLogger("coach.rooms")
router = APIRouter(dependencies=needs("rooms"))
Source = Literal["camera", "remote", "synthetic"]
Style = Literal["turns", "together"]
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"            # 不用 0/O/1/I
MAX_MEMBERS = 8                                          # 輪流的人數；同時的上限是 rooms.max_players
MAX_ROOMS = 20
COUNT = {3: "cue_go_3", 2: "cue_go_2", 1: "cue_go_1", 0: "cue_go"}
PUSH_S = 0.25                                            # 手機上的比分多久更新一次
LAST_WORDS_S = 1.5                                       # 時間到之後多留這麼久，語音才說得完


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid")
    player: str
    card: str
    source: Source = "camera"


class Room(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_ver: Literal[1] = 1
    code: str = Field(pattern=f"^[{ALPHABET}]{{4}}$")
    host: str                                            # 建立者；比賽結束後換回他
    created: str
    used: float                                          # Unix 時間；太久沒動作就關閉
    lang: str
    mode: Mode
    style: Style = "turns"
    card: str                                            # 新加入的人用這張卡
    level: int = Field(2, ge=1, le=5)
    handicap: bool = False
    members: list[Member] = []
    phase: Literal["lobby", "ready", "gather", "live", "done"] = "lobby"
    turn: int = 0
    match_id: str = ""
    match: Match | None = None


class Throttle:
    """猜房間碼：同一個來源連續錯 10 次，暫停 1 分鐘。全部來源加起來太多也暫停（換 IP 也沒有用）。"""

    def __init__(self, wrong: int, block_s: float, clock: Callable[[], float] = time.monotonic):
        self.wrong, self.block_s, self.clock = wrong, block_s, clock
        self._lock = threading.Lock()
        self._bad: dict[str, tuple[int, float]] = {}     # 來源 → (連續錯幾次, 最後一次)
        self._all: list[float] = []

    def blocked(self, who: str) -> bool:
        with self._lock:
            now = self.clock()
            self._all = [t for t in self._all if now - t < self.block_s]
            n, last = self._bad.get(who, (0, 0.0))
            return (n >= self.wrong and now - last < self.block_s) or len(self._all) >= 10 * self.wrong

    def note(self, who: str, ok: bool) -> None:
        with self._lock:
            now = self.clock()
            if ok:
                self._bad.pop(who, None)
                return
            n, last = self._bad.get(who, (0, 0.0))
            self._bad[who] = (1 if n >= self.wrong and now - last >= self.block_s else n + 1, now)
            self._all.append(now)
            if len(self._bad) > 1000:                    # 記憶體有上限：丟掉最舊的
                del self._bad[min(self._bad, key=lambda k: self._bad[k][1])]


class Refused(Exception):
    """不能做這個動作；key 是 i18n 的說明。"""

    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


class Leg:
    """一位玩家正在做的那一組。由那位玩家的引擎執行緒更新。"""

    def __init__(self, player: str, svc):
        self.player, self.svc = player, svc
        self.ready = False                               # 通過架機檢查了
        self.stopping = False
        self.seen = time.perf_counter()                  # 最後一次有影格（真實時間）
        self.go_at: float | None = None                  # 倒數完的時刻（影格的時間戳）
        self.now = 0.0
        self.shift: float | None = None                  # 這個來源的時鐘 → perf_counter；鏡頭與手機本來就是
        self.count: int | None = None
        self.setup: list[str] = []


class RoomRunner:
    def __init__(self, room: Room, hub: EngineHub, catalog: Callable, folder: Path):
        self.room, self.hub, self.catalog = room, hub, catalog
        self.cfg = hub.get(hub.first).service.cfg
        self.path = folder / f"{room.code}.json"
        self.lock = threading.RLock()                    # 不可以拿著它等引擎結束：引擎執行緒也要用
        self.legs: dict[str, Leg] = {}
        self._live: Match | None = None                  # 這一棒進行中的比分；做完才放回 room.match
        self._note = ""

    @property
    def leg(self) -> Leg | None:
        """輪流：正在上場的那一位。"""
        return next(iter(self.legs.values()), None)

    # ─────────────── 存檔 ───────────────
    def save(self) -> None:
        self.room.used = time.time()
        self.push()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.path, self.room.model_dump())
        except OSError:
            log.exception("could not save %s", self.path)

    # ─────────────── 名單 ───────────────
    def _need(self, *phases: str) -> None:
        if self.room.phase not in phases:
            raise Refused("room.err.phase")

    def add(self, player: str, source: Source, card: str | None = None) -> None:
        with self.lock:
            self._need("lobby")
            if any(m.player == player for m in self.room.members):
                return
            if len(self.room.members) >= MAX_MEMBERS:
                raise Refused("room.err.full")
            if self.hub.players.get(player).hidden:      # 移除過的人又回來了
                self.hub.players.change(player, hidden=False)
            self.room.members.append(Member(player=player, card=card or self.room.card, source=source))
            self.save()

    def add_new(self, name: str) -> None:
        """在房間裡直接新增一位玩家，用筆電鏡頭輪流上場。目前選的玩家不變。"""
        with self.lock:
            self._need("lobby")
            if self.room.style != "turns":               # 同時對戰：其他人要用自己的手機掃 QR 加入
                raise Refused("room.err.one_camera")
            if len(self.room.members) >= MAX_MEMBERS:
                raise Refused("room.err.full")
            try:
                player = self.hub.players.add(name).id
            except ValueError:
                raise Refused("room.err.name") from None
            self.add(player, "camera")

    def change(self, player: str, card: str | None, source: Source | None) -> None:
        with self.lock:
            self._need("lobby")
            m = next((m for m in self.room.members if m.player == player), None)
            if m is None:
                raise Refused("room.err.member")
            m.card, m.source = card or m.card, source or m.source
            self.save()

    def leave(self, player: str) -> None:
        """大廳：從名單拿掉。比賽中：退出，成績與造成的傷害保留。"""
        with self.lock:
            r = self.room
            if r.phase == "lobby":
                self._forget(player)
                r.members = [m for m in r.members if m.player != player]
                self.save()
                return
            self._need("ready", "live")
            if player not in r.match.scores:
                raise Refused("room.err.member")
            if self.leg is not None and self.leg.player == player:
                self._live.finish(player, "left")
                self.leg.svc.stop(wait=False)            # 之後由 _watch 換下一位
                return
            for m in filter(None, (r.match, self._live)):
                m.finish(player, "left")
            if r.phase == "ready":
                self._next()

    # ─────────────── 比賽 ───────────────
    def _rules(self) -> Rules:
        c, b, o = self.cfg.rooms, self.cfg.battle, self.cfg.overtime
        return Rules(turn_s=c.turn_s, time_s=c.time_s, grace_s=c.grace_s, idle_s=c.idle_end_s, bad_reps=c.bad_reps, warnings=o.warnings,
                     limits=o.max_reps, hp_base=b.hp_base, hp_per_level=b.hp_per_level, hp_factor=c.hp_factor, handicap=self.room.handicap)

    def _score(self, m: Member) -> Score:
        spec, per = self.catalog()[m.card], self.cfg.xp.per_unit
        base = next((c.id for c in self.catalog().by_exercise(spec.exercise) if c.axis == "base"), m.card)
        return Score(card=m.card, family=spec.exercise, seconds=spec.exercise == "plank",
                     weight=round(per.get(m.card, 1.0) / per.get(base, 1.0), 3))

    def begin(self) -> None:
        with self.lock:
            self._new_match()
            self.room.phase = "ready"
            self.save()

    def _new_match(self) -> None:
        self._need("lobby", "done")
        r = self.room
        try:
            r.match = Match.new(r.mode, self._rules(), {m.player: self._score(m) for m in r.members}, r.level)
        except ValueError as e:
            raise Refused("room.err.same_card" if "same card" in str(e) else "room.err.players") from None
        r.match_id = f"{r.code}_{datetime.now():%Y%m%d_%H%M%S}"
        r.turn, self._note = 0, ""

    @property
    def current(self) -> Member | None:
        r = self.room
        return r.members[r.turn] if r.phase in ("ready", "live") and r.turn < len(r.members) else None

    def start_turn(self) -> None:
        with self.lock:
            self._need("ready")
            self._live = self.room.match.model_copy(deep=True)
            try:
                leg = self._launch(self.current)
            except Exception:
                self._live = None
                raise
            self.room.phase, self._note = "live", ""
            self.save()                                  # 存的是這一棒開始之前的比分
            threading.Thread(target=self._watch, args=(leg,), name="room", daemon=True).start()

    def _launch(self, m: Member) -> Leg:
        """開始這個人的那一組（就是一組普通訓練）。"""
        from coach.web.coach_analysis import start_without_analysis
        if m.source == "remote" and not self.cfg.features.phone_camera:
            raise Refused("room.err.phone_off")
        if m.source != "remote" and self.hub.host != m.player and not self.hub.switch(m.player):
            raise Refused("player.busy")
        svc, spec = self.hub.get(m.player).service, self.catalog()[m.card]
        if svc.running:
            raise Refused("player.busy")
        leg = self.legs[m.player] = Leg(m.player, svc)
        self.hub.on_stage.add(m.player)
        svc.on_step = lambda session, tick, t: self._step(leg, session, tick, t)
        cli = ["session.side_only_squat=true"] if spec.exercise == "squat" and spec.two_stage else []
        if self.room.style == "together":                # 分割畫面只要乾淨的骨架；次數由房間自己顯示（倒數前的不算）
            cli.append("web.preview=skeleton")
        if m.source == "synthetic":
            cli.append(f"source.synthetic.seconds={self.cfg.rooms.turn_s * 5:.0f}")
        try:
            start_without_analysis(svc, m.card, lang=svc.own.lang, source=m.source, extra_cli=cli)
        except Exception:
            svc.on_step = None
            del self.legs[m.player]
            self.hub.on_stage.discard(m.player)
            raise
        return leg

    def stop_turn(self) -> None:
        """自己按結束：做到目前為止的都算。"""
        with self.lock:
            self._need("live")
            self._live.finish(self.leg.player, "stopped")
            self.leg.svc.finish_in(LAST_WORDS_S)

    def skip(self) -> None:
        """這一位不上場了。"""
        with self.lock:
            self._need("ready")
            self.leave(self.current.player)

    # ─────────────── 引擎執行緒 ───────────────
    def _start_time(self, leg: Leg, t: float) -> float | None:
        """這個人從什麼時刻開始計分。輪流：自己準備好就倒數。None = 還在等。"""
        return t + self.cfg.rooms.countdown_s

    def _step(self, leg: Leg, session, tick, t: float) -> list[CueRequest]:
        with self.lock:
            m = self._live
            if m is None or self.legs.get(leg.player) is not leg:
                return []
            leg.now, leg.seen, say = t, time.perf_counter(), []
            if leg.shift is None:
                leg.shift = leg.seen - t if leg.svc.status().get("source") == "synthetic" else 0.0
            if session.state != "counting":
                leg.setup = [i18n.t(f"check.{c.name}") for c in tick.setup.checks if c.status == "fail"] if tick.setup is not None else []
                return []
            svc, p = leg.svc, leg.player
            leg.ready, leg.setup = True, []
            if leg.go_at is None:                        # 通過架機檢查：倒數 3、2、1
                leg.go_at = self._start_time(leg, t)
                if leg.go_at is None:
                    return []
            left = max(0, math.ceil(leg.go_at - t - 1e-6))
            if left != leg.count:
                leg.count = left
                if left in COUNT:
                    say.append(COUNT[left])
                if left == 0:
                    m.go(p, leg.go_at)
                    if m.limit_s is not None:            # 鏡頭斷了、沒有影格時，時間照走
                        svc.finish_in(m.limit_s + m.rules.grace_s + 2 * LAST_WORDS_S)
            before = m.scores[p].end
            if left == 0 and before is None:
                for e in tick.events:
                    if e.kind == "rep" and e.rep is not None:
                        m.rep(p, e.rep.valid, e.rep.t_start, e.rep.t_end)
                    elif e.kind == "hold_break":
                        m.hold_break(p, t)
                if session.is_hold:
                    m.hold(p, session.hold.effective_s, session.hold.total_s, t)
                if m.limit_s is None:                    # 耐久賽沒有總時間：影格斷了太久就結束
                    svc.finish_in(m.rules.idle_s + 2 * LAST_WORDS_S)
                if m.tick(p, t, not session.is_hold and session.fsm.in_rep, session.safety_warnings):
                    say.append("cue_turn_done")
                    svc.finish_in(LAST_WORDS_S)
            return [CueRequest(c, "cognitive", LOW_PRIORITY, t, time.perf_counter()) for c in say]

    def _watch(self, leg: Leg) -> None:
        """等這一組真的結束（存檔也完成），再換下一位。"""
        svc = leg.svc
        while svc.running:
            svc.wait(PUSH_S)
            self.push()
        with self.lock:
            svc.on_step = None
            if self._live is None:                       # 伺服器要關
                return
            r, live, summ = self.room, self._live, svc.summaries.get(svc.current_id or "")
            s = live.scores[leg.player]
            broken = summ is None or summ.get("interrupted") or svc.last_error or (s.t0 is None and s.end is None)
            self.hub.on_stage.discard(leg.player)
            self.legs, self._live = {}, None
            if broken and s.end != "left":               # 鏡頭打不開、引擎出錯、檢查還沒過就停了：這一棒重來
                r.phase, self._note = "ready", "room.retry"
                self.save()
                return
            live.finish(leg.player, "stopped")
            r.match = live
            self._next()

    def _next(self) -> None:
        """換到下一位還沒上場的人；都做完就結算。"""
        r = self.room
        r.turn = next((n for n, m in enumerate(r.members) if m.player in r.match.scores and r.match.scores[m.player].end is None), len(r.members))
        if r.turn < len(r.members):
            r.phase = "ready"
            self.save()
            return
        self._conclude()

    def _conclude(self) -> None:
        r = self.room
        winners = r.match.winners()
        if r.mode != "pve" and len(winners) == 1:
            who = next(m for m in r.members if m.player == winners[0])
            xp = self.hub.get(who.player).service.xp
            if xp is not None and who.source in REAL:    # 合成示範不給分
                try:
                    xp.add_versus(r.match_id, True)
                except Exception:                        # noqa: BLE001  XP 存不了，比賽還是要能結束
                    log.exception("could not save the XP of %s", r.match_id)
        self.hub.switch(r.host)
        r.phase = "done"                                 # 最後才換階段：看到「已結束」時，XP 已經加好、玩家已經換回來
        self.save()

    def _headline(self, m: Match) -> dict:
        names = [self.hub.players.name(p) for p in m.winners()]
        both = i18n.t("joint.sep").join(names)
        if m.mode == "pve":
            head = i18n.t("room.won", n=len(m.boss.defeated)) if m.boss.defeated else i18n.t("room.lost", hp=m.boss.hp)
        else:
            head = i18n.t("room.nobody") if not names else i18n.t("room.winner" if len(names) == 1 else "room.tie", name=both)
        mvp = m.mvp() if m.mode == "pve" else None
        return {"headline": head, "mvp": mvp, "mvp_text": i18n.t("room.mvp", name=self.hub.players.name(mvp), n=m.scores[mvp].damage) if mvp else ""}

    def shutdown(self) -> None:
        """伺服器要關：檔案停在這一棒開始之前。"""
        with self.lock:
            for leg in self.legs.values():
                leg.svc.on_step = None
            self._live = None

    # ─────────────── 大螢幕 ───────────────
    def view(self) -> dict:
        with self.lock, i18n.using(self.room.lang):
            r, cat = self.room, self.catalog()
            m, now = self._live or r.match, self.current
            rows = []
            for x in r.members:
                p, s = self.hub.players.get(x.player), m.scores.get(x.player) if m else None
                rows.append({"player": x.player, "name": self.hub.players.name(x.player), "color": p.color, "card": x.card, "card_name": card_name(cat, x.card),
                             "source": x.source, "now": now is not None and now.player == x.player} | ({} if s is None else {
                                 "valid": s.valid, "attempted": s.attempted, "points": s.points, "combo": s.combo, "best": s.best, "damage": s.damage,
                                 "seconds": s.seconds, "end": s.end, "end_text": i18n.t(f"room.end.{s.end}") if s.end else ""}))
                leg = self.legs.get(x.player)
                if r.style == "together":
                    rows[-1] |= {"ready": leg is not None and leg.ready, "setup": leg.setup if leg else [],
                                 "connected": x.source != "remote" or self.hub.get(x.player).service.watched}
            out = {"code": r.code, "mode": r.mode, "style": r.style, "phase": r.phase, "handicap": r.handicap, "level": r.level, "members": rows,
                   "note": i18n.t(self._note) if self._note else "", "boss": m.boss.model_dump() if m and m.boss else None}
            leg = max(self.legs.values(), key=lambda x: (x.go_at is not None, x.now), default=None)
            if leg is not None and m is not None:
                out |= {"setup": leg.setup, "count": leg.count if leg.go_at is not None else None, "left_s": m.left_s(leg.player, leg.now),
                        "camera": any(x.source != "remote" and x.player in self.legs for x in r.members)}
            if r.phase == "done":
                out |= {"ranking": [{"place": n, "player": p} for n, p in m.ranking()], "winners": m.winners()} | self._headline(m)
            return out


    # ─────────────── 手機 ───────────────
    def push(self) -> None:
        """每個人只收到自己的詳細事件（引擎送的）；房間只多送名字與比分。"""
        with self.lock:
            for m in self.room.members:
                svc = self.hub.get(m.player).service
                svc.room_event = lambda p=m.player: self.event(p)                 # 手機重連後也看得到比分
                svc.publish(self.event(m.player))

    def _forget(self, player: str) -> None:
        """離開或房間關閉：手機收起比分。"""
        svc = self.hub.get(player).service
        svc.room_event = lambda: None
        svc.publish({"type": "room", "phase": "closed"})

    def event(self, player: str) -> dict | None:
        with self.lock:
            r = self.room
            if not any(m.player == player for m in r.members):
                return None
            with i18n.using(self.hub.get(player).service.own):
                m, leg, now = self._live or r.match, self.legs.get(player), self.current
                mine = m.scores.get(player) if m else None
                if r.phase == "done":
                    text = self._headline(m)["headline"]
                elif mine is not None and mine.end is not None:
                    text = i18n.t(f"room.end.{mine.end}")
                elif r.phase == "ready" or (r.phase == "live" and now is not None and r.style == "turns"):
                    text = i18n.t("room.phone.you" if now.player == player else "room.phone.other", name=self.hub.players.name(now.player))
                elif r.phase == "gather":
                    text = i18n.t("room.phone.waiting" if leg is not None and leg.ready else "room.phone.setup")
                else:
                    text = i18n.t("room.phone.lobby") if r.phase == "lobby" else ""
                scores = [] if m is None else [{"name": self.hub.players.name(p), "color": self.hub.players.get(p).color, "me": p == player,
                                                "score": s.points if m.rules.handicap and r.mode != "pve" else s.valid, "damage": s.damage} for p, s in m.scores.items()]
                return {"type": "room", "phase": r.phase, "text": text, "players": scores,
                        "boss": m.boss.model_dump(include={"level", "hp", "max_hp"}) if m and m.boss else None,
                        "count": leg.count if leg is not None and leg.go_at is not None else None,
                        "left_s": m.left_s(player, leg.now) if leg is not None and m is not None and leg.go_at is not None else None}


class Together(RoomRunner):
    """同時對戰（v4 RM2；E14 §5）：每人一支手機，其中一人可以用筆電鏡頭。"""

    def __init__(self, *a):
        super().__init__(*a)
        self.go_at: float | None = None                  # 大家共同的「開始」；所有來源都換算到同一個時鐘
        self._go_wall = 0.0

    @property
    def current(self) -> None:
        return None

    def begin(self) -> None:
        with self.lock:
            members = self.room.members
            if len(members) > self.hub.cfg.max_players:
                raise Refused("room.err.too_many")
            if sum(m.source != "remote" for m in members) > 1:
                raise Refused("room.err.one_camera")
            if any(m.source == "remote" and not self.hub.get(m.player).service.watched for m in members):
                raise Refused("room.err.no_phone")
            self._new_match()
            self._live, self.go_at, self.legs = self.room.match.model_copy(deep=True), None, {}
            try:
                for m in sorted(members, key=lambda m: m.source == "remote"):     # 先換好筆電鏡頭的主人
                    self._launch(m)
            except Exception:
                for leg in self.legs.values():
                    leg.svc.on_step = None
                    leg.svc.stop(wait=False)
                    self.hub.on_stage.discard(leg.player)
                self.legs, self._live, self.room.phase, self.room.match = {}, None, "lobby", None
                self.save()
                raise
            self.room.phase = "gather"
            self.save()
            threading.Thread(target=self._watch_all, args=(self._live,), name="room", daemon=True).start()

    def start_turn(self) -> None:
        """有人一直沒通過檢查：主持人先開始。還沒準備好的人之後加入，時間照走。"""
        with self.lock:
            self._need("gather")
            if not any(leg.ready for leg in self.legs.values()):
                raise Refused("room.err.nobody_ready")
            self._go()

    def _go_if_ready(self) -> None:
        left = [x for p, x in self.legs.items() if self._live.scores[p].end is None]
        if self.go_at is None and left and all(x.ready for x in left):
            self._go()

    def _go(self) -> None:
        latest = max(leg.now + (leg.shift or 0.0) for leg in self.legs.values() if leg.ready)
        self.go_at = max(time.perf_counter(), latest) + self.cfg.rooms.countdown_s      # 影格可能是斷線前的舊時間
        self._go_wall = time.perf_counter() + self.cfg.rooms.countdown_s
        self.room.phase = "live"
        self.push()                                      # 不存檔：重開伺服器時這一場從大廳重來

    def _start_time(self, leg: Leg, t: float) -> float | None:
        self._go_if_ready()
        if self.go_at is None:
            return None
        at = self.go_at - leg.shift
        return t if self._live.limit_s is None and t - at > 1 else at             # 耐久賽晚加入：從加入時開始算

    def stop_turn(self) -> None:
        with self.lock:
            self._need("gather", "live")
            for p in self.legs:
                self._live.finish(p, "stopped")

    def skip(self) -> None:
        raise Refused("room.err.phase")

    def leave(self, player: str) -> None:
        with self.lock:
            if self.room.phase == "lobby":
                super().leave(player)
                return
            self._need("gather", "live")
            if player not in self.legs:
                raise Refused("room.err.member")
            self._live.finish(player, "left")            # _watch_all 會停掉他的引擎；其他人都準備好就開始
            self._go_if_ready()

    def _watch_all(self, m: Match) -> None:
        last = 0.0
        while True:
            time.sleep(0.05)
            with self.lock:
                if self._live is not m:                  # 伺服器要關
                    return
                now = time.perf_counter()
                for p, leg in self.legs.items():
                    s = m.scores[p]
                    if s.end is None and m.limit_s is None and s.t0 is None and self.go_at is not None and now > self._go_wall + self.cfg.rooms.wait_setup_s:
                        m.finish(p, "idle")              # 先開始之後，一直沒通過架機檢查
                    if s.end is None and self._gone(m, leg, now):
                        m.finish(p, "time" if m.limit_s is not None and leg.svc.running else "lost")
                    if s.end is not None and not leg.stopping:
                        leg.stopping = True
                        leg.svc.finish_in(LAST_WORDS_S if self.go_at is not None else 0)
                if now - last > PUSH_S:
                    last = now
                    self.push()
                if m.over and not any(leg.svc.running for leg in self.legs.values()):
                    for leg in self.legs.values():
                        leg.svc.on_step = None
                        self.hub.on_stage.discard(leg.player)
                    started, self.legs, self._live = self.go_at is not None, {}, None
                    if started:
                        self.room.match = m
                        self._conclude()
                    else:                                # 還沒開始就取消了
                        self.room.match, self.room.phase = None, "lobby"
                        self.save()
                    return

    def _gone(self, m: Match, leg: Leg, now: float) -> bool:
        """斷線：限時賽時間照走；耐久賽斷線太久就結束那個人。重連後次數保留。"""
        if not leg.svc.running:
            return True
        if self.go_at is None:
            return False
        if m.limit_s is not None:
            return now > self._go_wall + m.limit_s + m.rules.grace_s + 2 * LAST_WORDS_S
        return now > self._go_wall and now - max(leg.seen, self._go_wall) > self.cfg.rooms.lost_s


def runner(room: Room, *a) -> RoomRunner:
    return (Together if room.style == "together" else RoomRunner)(room, *a)


class Rooms:
    def __init__(self, hub: EngineHub, catalog: Callable):
        svc = hub.get(hub.first).service
        self.hub, self.catalog, self.cfg = hub, catalog, svc.cfg.rooms
        self.folder = svc.data_dir / "rooms"
        self.throttle = Throttle(self.cfg.wrong_codes, self.cfg.block_s)
        self._lock = threading.Lock()
        self._all: dict[str, RoomRunner] = {}
        self._load()

    def _load(self) -> None:
        for f in sorted(self.folder.glob("*.json")):
            try:
                room = Room.model_validate_json(f.read_text(encoding="utf-8"))
                if room.code != f.stem or room.lang not in i18n.LANGS or room.host not in self.hub.players:
                    raise ValueError("does not fit")
                if any(m.player not in self.hub.players or m.card not in self.catalog() for m in room.members):
                    raise ValueError("unknown player or card")
                if room.phase != "lobby" and (room.match is None or set(room.match.scores) - {m.player for m in room.members}):
                    raise ValueError("no match")
            except (OSError, ValueError, ValidationError) as e:
                log.warning("Ignoring unusable %s: %s", f, e)
                continue
            if time.time() - room.used < self.cfg.idle_close_s:
                if room.style == "together" and room.phase in ("gather", "live"):    # 一起做的不能從中間接：回大廳
                    room.phase, room.match = "lobby", None
                room.phase = "ready" if room.phase == "live" else room.phase        # 輪流：這一棒重來
                r = self._all[room.code] = runner(room, self.hub, self.catalog, self.folder)
                r.push()

    def _sweep(self) -> None:
        for code, r in list(self._all.items()):
            if not r.legs and time.time() - r.room.used >= self.cfg.idle_close_s:
                del self._all[code]

    def get(self, code: str) -> RoomRunner | None:
        with self._lock:
            self._sweep()
            return self._all.get(code.upper())

    def all(self) -> list[RoomRunner]:
        with self._lock:
            self._sweep()
            return sorted(self._all.values(), key=lambda r: r.room.created, reverse=True)

    def create(self, mode: Mode, card: str, level: int, handicap: bool, style: Style = "turns") -> RoomRunner:
        with self._lock:
            self._sweep()
            if len(self._all) >= MAX_ROOMS:
                raise Refused("room.err.rooms")
            code = next(c for c in iter(lambda: "".join(secrets.choice(ALPHABET) for _ in range(4)), None) if c not in self._all)
            room = Room(code=code, host=self.hub.host, created=datetime.now().astimezone().isoformat(timespec="seconds"), used=time.time(),
                        lang=i18n.get_lang(), mode=mode, style=style, card=card, level=level, handicap=handicap)
            r = self._all[code] = runner(room, self.hub, self.catalog, self.folder)
            r.save()
            return r

    def close(self, code: str) -> None:
        r = self.get(code)
        if r is None:
            return
        with r.lock:
            if r.legs:
                raise Refused("player.busy")
            for m in r.room.members:
                r._forget(m.player)
            with self._lock:
                self._all.pop(r.room.code, None)
            try:
                r.path.unlink(missing_ok=True)
            except OSError:
                log.exception("could not delete %s", r.path)

    def shutdown(self) -> None:
        for r in self.all():
            r.shutdown()


# ─────────────── 本機：建立與控制 ───────────────
def _rooms(request: Request) -> Rooms:
    return request.app.state.rooms


def _room(request: Request, code: str) -> RoomRunner:
    r = _rooms(request).get(code)
    if r is None:
        raise HTTPException(404, i18n.t("room.err.gone"))
    return r


def _mine(request: Request, *players: str) -> None:
    """連結了 Google 的玩家要先登入才能加入房間：在房間裡做的組數會記進他的紀錄。加入之後就不用再登入。"""
    if not all(may_use(request, p) for p in players):
        raise HTTPException(403, i18n.t("login.room"))


def _do(action: Callable[[], None], code: str) -> RedirectResponse:
    try:
        action()
    except Refused as e:
        raise HTTPException(409, i18n.t(e.key)) from e
    return RedirectResponse(f"/room/{code}", status_code=303)


@router.get("/rooms", response_class=HTMLResponse)
def rooms_page(request: Request):
    from coach.web.routes import catalog, render
    cat = catalog()
    return render(request, "rooms.html", rooms=[r.room for r in _rooms(request).all()], modes=Mode.__args__,
                  cards=[(c.id, card_name(cat, c.id), c.difficulty) for c in cat.values()])


@router.post("/api/rooms")
def new_room(request: Request, mode: Annotated[Mode, Form()], card: str = Form(...), level: int = Form(2, ge=1, le=5),
             handicap: bool = Form(False), players: Annotated[tuple[str, ...], Form()] = (), style: Annotated[Style, Form()] = "turns"):
    rooms = _rooms(request)
    if style == "together" and not request.app.state.service.cfg.features.versus:
        raise HTTPException(404)
    if card not in rooms.catalog() or any(p not in rooms.hub.players for p in players):
        raise HTTPException(422)
    _mine(request, *players)
    try:
        r = rooms.create(mode, card, level, handicap, style)
        for p in players:
            r.add(p, "remote" if style == "together" and p != rooms.hub.host else "camera")
    except Refused as e:
        raise HTTPException(409, i18n.t(e.key)) from e
    return RedirectResponse(f"/room/{r.room.code}", status_code=303)


@router.post("/api/rooms/remove")
def remove_players(request: Request, players: Annotated[tuple[str, ...], Form()] = ()):
    """把勾選的人從名單移除（紀錄都留著）。還在房間裡的人不動。"""
    rooms = _rooms(request)
    busy = {m.player for r in rooms.all() for m in r.room.members}
    for p in players:
        if p not in busy:
            rooms.hub.hide(p)
    return RedirectResponse("/rooms", status_code=303)


@router.get("/room/{code}", response_class=HTMLResponse)
def screen(request: Request, code: str):
    from coach.web.routes import catalog
    r = _room(request, code)
    cat, hub = catalog(), _rooms(request).hub
    with i18n.using(r.room.lang):
        inside = {m.player for m in r.room.members}
        return request.app.state.templates.TemplateResponse(request, "room.html", {
            "r": r.view(), "cards": [(c.id, card_name(cat, c.id)) for c in cat.values()], "phone": request.app.state.public_url,
            "others": [p for p in hub.view()["all"] if p["id"] not in inside]})


@router.get("/api/room/{code}")
def state(request: Request, code: str):
    return _room(request, code).view()


@router.get("/api/room/{code}/view/{player}.mjpg")
async def watch(request: Request, code: str, player: str, max_frames: int | None = None):
    """大螢幕的分割畫面：某一位玩家現在的樣子。用手機的人只有骨架，因為影像不離開手機。"""
    r = _room(request, code)

    def inside() -> bool:
        return any(m.player == player for m in r.room.members)
    if not inside():
        raise HTTPException(404)
    return mjpeg(request, r.hub.get(player).service, inside, max_frames)


@router.get("/api/room/{code}/qr")
def room_qr(request: Request, code: str):
    r, url = _room(request, code), request.app.state.public_url
    if url is None:
        raise HTTPException(409, "no public address yet; run tools/tunnel.ps1")
    return Response(qr_png(f"{url}/join/{r.room.code}"), media_type="image/png", headers={"cache-control": "no-store"})


@router.post("/api/room/{code}/member")
def member(request: Request, code: str, player: str = Form(""), name: str = Form(""), card: str | None = Form(None), source: Annotated[Source | None, Form()] = None,
           what: Literal["add", "new", "change", "leave"] = Form("change")):
    r = _room(request, code)
    if what == "new":
        return _do(lambda: r.add_new(name), code)
    if player not in r.hub.players or (card is not None and card not in r.catalog()):
        raise HTTPException(422)
    if what != "leave":
        _mine(request, player)
    return _do({"add": lambda: r.add(player, source or "camera", card), "change": lambda: r.change(player, card, source),
                "leave": lambda: r.leave(player)}[what], code)


@router.post("/api/room/{code}/{action}")
def control(request: Request, code: str, action: Literal["begin", "start", "stop", "skip", "close"]):
    r = _room(request, code)
    if action == "close":
        _do(lambda: _rooms(request).close(code), code)
        return RedirectResponse("/rooms", status_code=303)
    return _do({"begin": r.begin, "start": r.start_turn, "stop": r.stop_turn, "skip": r.skip}[action], code)


# ─────────────── 對外：加入 ───────────────
join_router = APIRouter(dependencies=needs("rooms", "phone_camera"))
COOKIE = "coach_join"


def _who(request: Request) -> str:
    """連線來源。經 Tunnel 進來的都是同一個本機位址，所以看 Cloudflare 加上的標頭。"""
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")


def _join_page(request: Request, code: str, lang: str | None, error: str = "", status: int = 200) -> HTMLResponse:
    lang = lang if lang in i18n.LANGS else i18n.get_lang()
    with i18n.using(lang):
        r = request.app.state.templates.TemplateResponse(request, "join.html", {
            "code": code, "lang": lang, "other": "en" if lang == "zh_TW" else "zh_TW", "error": i18n.t(error, n=MAX_NAME) if error else "", "max_name": MAX_NAME},
            status_code=status)
    # 不能用 no-referrer：瀏覽器送出表單時會把 Origin 寫成 null，same_origin 就會擋掉「加入」
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Cache-Control"] = "no-store"
    r.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'self'; form-action 'self'; img-src data:"
    return r


def _find(request: Request, code: str) -> RoomRunner | HTMLResponse:
    rooms, who = _rooms(request), _who(request)
    if rooms.throttle.blocked(who):
        return _join_page(request, "", None, "join.blocked", 429)
    r = rooms.get(code)
    rooms.throttle.note(who, r is not None)
    return r if r is not None else _join_page(request, "", None, "join.wrong", 404)


@join_router.get("/join/{code}", response_class=HTMLResponse)
def join_page(request: Request, code: str, lang: str | None = None):
    r = _find(request, code)
    return r if isinstance(r, HTMLResponse) else _join_page(request, r.room.code, lang or r.room.lang)


@join_router.post("/join/{code}", response_class=HTMLResponse)
def join(request: Request, code: str, name: str = Form(""), lang: str | None = Form(None)):
    r = _find(request, code)
    if isinstance(r, HTMLResponse):
        return r
    lang = lang if lang in i18n.LANGS else r.room.lang
    known = same_player_cookie(request.app, request.cookies.get(COOKIE))      # 同一支手機重新整理：不要變成兩個人
    try:
        with i18n.using(lang):
            if known is None or known not in {m.player for m in r.room.members}:
                with r.lock:
                    r._need("lobby")
                    if len(r.room.members) >= MAX_MEMBERS:
                        raise Refused("room.err.full")
                    known = r.hub.players.add(name).id
                    r.add(known, "remote")
    except Refused as e:
        return _join_page(request, r.room.code, lang, e.key, 409)
    except ValueError:
        return _join_page(request, r.room.code, lang, "player.bad_name", 422)
    token = r.hub.token(known)
    out = RedirectResponse(f"/cam?k={token}&lang={lang}", status_code=303)
    out.set_cookie(COOKIE, token, max_age=int(r.hub.cfg.idle_close_s), path="/join", httponly=True, samesite="lax", secure=not access.is_local(request.headers))
    return out


def valid_code(text: str) -> bool:
    return re.fullmatch(r"[A-Za-z0-9]{4}", text) is not None
