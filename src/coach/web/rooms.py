"""房間：輪流的接力 Boss、限時賽、耐久賽（v4 RM1；docs/v4/E14 §3、§4）。

    lobby ─► ready（輪到某人，按開始）─► live（一組普通訓練）─► ready（下一位）… ─► done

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
from coach.web.gate import needs, same_player_cookie
from coach.web.hub import MAX_NAME, EngineHub
from coach.web.phone_link import qr_png
from coach.web.plans import card_name

log = logging.getLogger("coach.rooms")
router = APIRouter(dependencies=needs("rooms"))
Source = Literal["camera", "remote", "synthetic"]
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"            # 不用 0/O/1/I
MAX_MEMBERS = 8                                          # 輪流的人數；同時的上限是 rooms.max_players
MAX_ROOMS = 20
COUNT = {3: "cue_go_3", 2: "cue_go_2", 1: "cue_go_1", 0: "cue_go"}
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
    card: str                                            # 新加入的人用這張卡
    level: int = Field(2, ge=1, le=5)
    handicap: bool = False
    members: list[Member] = []
    phase: Literal["lobby", "ready", "live", "done"] = "lobby"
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
    """一位玩家正在做的那一組。由那位玩家的引擎執行緒呼叫 step。"""

    def __init__(self, player: str, sid: str):
        self.player, self.sid = player, sid
        self.go_at: float | None = None                  # 倒數完的時刻（影格的時間戳）
        self.now = 0.0
        self.count: int | None = None
        self.setup: list[str] = []


class RoomRunner:
    def __init__(self, room: Room, hub: EngineHub, catalog: Callable, folder: Path):
        self.room, self.hub, self.catalog = room, hub, catalog
        self.cfg = hub.get(hub.first).service.cfg
        self.path = folder / f"{room.code}.json"
        self.lock = threading.RLock()                    # 不可以拿著它等引擎結束：引擎執行緒也要用
        self.leg: Leg | None = None
        self._live: Match | None = None                  # 這一棒進行中的比分；做完才放回 room.match
        self._note = ""

    # ─────────────── 存檔 ───────────────
    def save(self) -> None:
        self.room.used = time.time()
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
            self.room.members.append(Member(player=player, card=card or self.room.card, source=source))
            self.save()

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
                r.members = [m for m in r.members if m.player != player]
                self.save()
                return
            self._need("ready", "live")
            if player not in r.match.scores:
                raise Refused("room.err.member")
            if self.leg is not None and self.leg.player == player:
                self._live.finish(player, "left")
                self.hub.get(player).service.stop(wait=False)       # 之後由 _watch 換下一位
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
            self._need("lobby", "done")
            r = self.room
            try:
                r.match = Match.new(r.mode, self._rules(), {m.player: self._score(m) for m in r.members}, r.level)
            except ValueError as e:
                raise Refused("room.err.same_card" if "same card" in str(e) else "room.err.players") from None
            r.match_id = f"{r.code}_{datetime.now():%Y%m%d_%H%M%S}"
            r.phase, r.turn, self._note = "ready", 0, ""
            self.save()

    @property
    def current(self) -> Member | None:
        r = self.room
        return r.members[r.turn] if r.phase in ("ready", "live") and r.turn < len(r.members) else None

    def start_turn(self) -> None:
        from coach.web.coach_analysis import start_without_analysis
        with self.lock:
            self._need("ready")
            m = self.current
            if m.source == "remote" and not self.cfg.features.phone_camera:
                raise Refused("room.err.phone_off")
            if m.source != "remote" and self.hub.host != m.player and not self.hub.switch(m.player):
                raise Refused("player.busy")
            svc = self.hub.get(m.player).service
            if svc.running:
                raise Refused("player.busy")
            spec = self.catalog()[m.card]
            self._live, self.leg = self.room.match.model_copy(deep=True), Leg(m.player, "")
            svc.on_step = self._step
            cli = ["session.side_only_squat=true"] if spec.exercise == "squat" and spec.two_stage else []
            if m.source == "synthetic":
                cli.append(f"source.synthetic.seconds={self.cfg.rooms.turn_s * 5:.0f}")
            try:
                self.leg.sid = start_without_analysis(svc, m.card, lang=svc.own.lang, source=m.source, extra_cli=cli)
            except Exception:
                svc.on_step = self.leg = self._live = None
                raise
            self.room.phase, self._note = "live", ""
            self.save()                                  # 存的是這一棒開始之前的比分
            threading.Thread(target=self._watch, args=(svc, self.leg, m.source), name="room", daemon=True).start()

    def stop_turn(self) -> None:
        """自己按結束：做到目前為止的都算。"""
        with self.lock:
            self._need("live")
            self._live.finish(self.leg.player, "stopped")
            self.hub.get(self.leg.player).service.finish_in(LAST_WORDS_S)

    def skip(self) -> None:
        """這一位不上場了。"""
        with self.lock:
            self._need("ready")
            self.leave(self.current.player)

    # ─────────────── 引擎執行緒 ───────────────
    def _step(self, session, tick, t: float) -> list[CueRequest]:
        with self.lock:
            leg, m = self.leg, self._live
            if leg is None or m is None:
                return []
            leg.now, say = t, []
            if session.state != "counting":
                leg.setup = [i18n.t(f"check.{c.name}") for c in tick.setup.checks if c.status == "fail"] if tick.setup is not None else []
                return []
            svc, p = self.hub.get(leg.player).service, leg.player
            if leg.go_at is None:                        # 通過架機檢查：倒數 3、2、1
                leg.go_at, leg.setup = t + self.cfg.rooms.countdown_s, []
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

    def _watch(self, svc, leg: Leg, source: str) -> None:
        """等這一組真的結束（存檔也完成），再換下一位。"""
        svc.wait()
        with self.lock:
            svc.on_step = None
            r, live, summ = self.room, self._live, svc.summaries.get(svc.current_id or "")
            s = live.scores[leg.player]
            broken = summ is None or summ.get("interrupted") or svc.last_error or (s.t0 is None and s.end is None)
            self.leg = self._live = None
            if broken and s.end != "left":               # 鏡頭打不開、引擎出錯、檢查還沒過就停了：這一棒重來
                r.phase, self._note = "ready", "room.retry"
                self.save()
                return
            live.finish(leg.player, "stopped")
            r.match, r.phase = live, "ready"
            self._next()

    def _next(self) -> None:
        """換到下一位還沒上場的人；都做完就結算。"""
        r = self.room
        r.turn = next((n for n, m in enumerate(r.members) if m.player in r.match.scores and r.match.scores[m.player].end is None), len(r.members))
        if r.turn < len(r.members):
            self.save()
            return
        r.phase = "done"
        self.save()
        winners = r.match.winners()
        if r.mode != "pve" and len(winners) == 1:
            who = next(m for m in r.members if m.player == winners[0])
            xp = self.hub.get(who.player).service.xp
            if xp is not None and who.source in REAL:    # 合成示範不給分
                xp.add_versus(r.match_id, True)
        self.hub.switch(r.host)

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
            if self.leg is not None:
                self.hub.get(self.leg.player).service.on_step = None

    # ─────────────── 大螢幕 ───────────────
    def view(self) -> dict:
        with self.lock, i18n.using(self.room.lang):
            r, cat = self.room, self.catalog()
            m, now, leg = self._live or r.match, self.current, self.leg
            rows = []
            for x in r.members:
                p, s = self.hub.players.get(x.player), m.scores.get(x.player) if m else None
                rows.append({"player": x.player, "name": self.hub.players.name(x.player), "color": p.color, "card": x.card, "card_name": card_name(cat, x.card),
                             "source": x.source, "now": now is not None and now.player == x.player} | ({} if s is None else {
                                 "valid": s.valid, "attempted": s.attempted, "points": s.points, "combo": s.combo, "best": s.best, "damage": s.damage,
                                 "seconds": s.seconds, "end": s.end, "end_text": i18n.t(f"room.end.{s.end}") if s.end else ""}))
            out = {"code": r.code, "mode": r.mode, "phase": r.phase, "handicap": r.handicap, "level": r.level, "members": rows,
                   "note": i18n.t(self._note) if self._note else "", "boss": m.boss.model_dump() if m and m.boss else None}
            if leg is not None:
                out |= {"setup": leg.setup, "count": leg.count if leg.go_at is not None else None, "left_s": m.left_s(leg.player, leg.now),
                        "camera": now.source != "remote"}
            if r.phase == "done":
                out |= {"ranking": [{"place": n, "player": p} for n, p in m.ranking()], "winners": m.winners()} | self._headline(m)
            return out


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
                room.phase = "ready" if room.phase == "live" else room.phase        # 重開：這一棒重來
                self._all[room.code] = RoomRunner(room, self.hub, self.catalog, self.folder)

    def _sweep(self) -> None:
        for code, r in list(self._all.items()):
            if r.leg is None and time.time() - r.room.used >= self.cfg.idle_close_s:
                del self._all[code]

    def get(self, code: str) -> RoomRunner | None:
        with self._lock:
            self._sweep()
            return self._all.get(code.upper())

    def all(self) -> list[RoomRunner]:
        with self._lock:
            self._sweep()
            return sorted(self._all.values(), key=lambda r: r.room.created, reverse=True)

    def create(self, mode: Mode, card: str, level: int, handicap: bool) -> RoomRunner:
        with self._lock:
            self._sweep()
            if len(self._all) >= MAX_ROOMS:
                raise Refused("room.err.rooms")
            code = next(c for c in iter(lambda: "".join(secrets.choice(ALPHABET) for _ in range(4)), None) if c not in self._all)
            room = Room(code=code, host=self.hub.host, created=datetime.now().astimezone().isoformat(timespec="seconds"), used=time.time(),
                        lang=i18n.get_lang(), mode=mode, card=card, level=level, handicap=handicap)
            r = self._all[code] = RoomRunner(room, self.hub, self.catalog, self.folder)
            r.save()
            return r

    def close(self, code: str) -> None:
        r = self.get(code)
        if r is None:
            return
        with r.lock:
            if r.leg is not None:
                raise Refused("player.busy")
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
             handicap: bool = Form(False), players: Annotated[tuple[str, ...], Form()] = ()):
    rooms = _rooms(request)
    if card not in rooms.catalog() or any(p not in rooms.hub.players for p in players):
        raise HTTPException(422)
    try:
        r = rooms.create(mode, card, level, handicap)
        for p in players:
            r.add(p, "camera")
    except Refused as e:
        raise HTTPException(409, i18n.t(e.key)) from e
    return RedirectResponse(f"/room/{r.room.code}", status_code=303)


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


@router.get("/api/room/{code}/qr")
def room_qr(request: Request, code: str):
    r, url = _room(request, code), request.app.state.public_url
    if url is None:
        raise HTTPException(409, "no public address yet; run tools/tunnel.ps1")
    return Response(qr_png(f"{url}/join/{r.room.code}"), media_type="image/png", headers={"cache-control": "no-store"})


@router.post("/api/room/{code}/member")
def member(request: Request, code: str, player: str = Form(...), card: str | None = Form(None), source: Annotated[Source | None, Form()] = None,
           what: Literal["add", "change", "leave"] = Form("change")):
    r = _room(request, code)
    if player not in r.hub.players or (card is not None and card not in r.catalog()):
        raise HTTPException(422)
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
    r.headers["Referrer-Policy"] = "no-referrer"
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
