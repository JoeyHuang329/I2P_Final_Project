"""多位玩家、每人一個引擎（v4 HUB1；docs/v4/E14 §2）。

* 玩家的資料在 `players/<id>/`；錄檔共用 `sessions/`，用 subject_id 區分是誰的。
* 預設玩家就是原本的 `session.subject_id`（s00），沿用原本的 `plans/` 與校準檔。
* 筆電的鏡頭與喇叭同時只有一位能用（host = 本機瀏覽器目前選的玩家），其他人要用手機。
* 每位玩家有自己的 EngineService、PlanRunner、手機 token 與語言。閒置太久就收掉，資料都在檔案裡。
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import shutil
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coach import i18n
from coach.app.engine_service import EngineFull, EngineService
from coach.progress import player_dir
from coach.recording.recorder import write_json_atomic
from coach.web import access
from coach.web.gate import LoginRequired, may_use, me, needs

log = logging.getLogger("coach.hub")
router = APIRouter(dependencies=needs("players"))
COLORS = ("#d7263d", "#1f78b4", "#1f8a4c", "#b26a00", "#7b3fa0", "#0f8b8d", "#c2477f", "#5c6b73")
MAX_NAME = 12
MAX_PROFILES = 200
LONG_AGO = "2000-01-01T00:00:00+00:00"


class Profile(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    name: str = Field(max_length=MAX_NAME)               # 空字串 = 還沒取名字
    color: str = Field(COLORS[0], pattern=r"^#[0-9a-fA-F]{6}$")
    created: str
    lang: str | None = None
    guest: bool = False                                  # 雲端的訪客：時間到就刪除（DP1）
    agreed: str | None = None                            # 雲端：什麼時候同意收集資料
    hidden: bool = False                                 # 從名單移除：紀錄都留著，手機再回來時會再出現
    auth: dict | None = None                             # {"google": sub}：只存 Google 帳號的固定編號（AU1）


def clean_name(name: str) -> str:
    """1–12 個看得到的字。控制字元、零寬字元、改變書寫方向的字元都拿掉：名字會出現在別人的畫面上。"""
    name = "".join(c for c in unicodedata.normalize("NFC", name) if unicodedata.category(c)[0] != "C" and c not in "\u2028\u2029")
    name = unicodedata.normalize("NFC", re.sub(r"\s+", " ", name).strip())          # 拿掉字元之後可能又可以合併
    if not 1 <= len(name) <= MAX_NAME:
        raise ValueError(f"a name has 1 to {MAX_NAME} characters")
    return name


def _linked(f: Path) -> bool:
    try:
        return b'"google"' in f.read_bytes()
    except OSError:
        return True


def _remove(folder: Path, root: Path) -> bool:
    """刪掉 root 底下的一個資料夾；不會跟著捷徑刪到別的地方。沒刪掉就回傳 False，之後再試。"""
    if folder.parent != root or folder.is_symlink() or not folder.is_dir():
        return True
    try:
        shutil.rmtree(folder)
        return True
    except OSError as e:
        log.warning("could not delete %s: %s", folder.name, e.__class__.__name__)
        return False


class Players:
    def __init__(self, data_dir: Path, first: str, most: int | None = None):
        self.most = most
        self.data_dir = data_dir
        self.first = first
        self._lock = threading.RLock()
        self._all = self._load()

    def _load(self) -> dict[str, Profile]:
        out = {self.first: Profile(id=self.first, name="", created="")}
        for f in sorted((self.data_dir / "players").glob("*/profile.json")):
            try:
                p = Profile.model_validate_json(f.read_text(encoding="utf-8"))
                if p.id != f.parent.name or (p.name and p.name != clean_name(p.name)):
                    raise ValueError("does not match its folder, or a bad name")
                out[p.id] = p
            except (OSError, ValueError, ValidationError) as e:
                log.warning("Ignoring unusable %s: %s", f, e)
                if f.parent.name == self.first and _linked(f):        # 檔案壞了也不能變成誰都可以看
                    out[self.first] = Profile(id=self.first, name="", created="", auth={"google": ""})
        return out

    def __contains__(self, player: str) -> bool:
        return player in self._all

    def get(self, player: str) -> Profile:
        return self._all[player]

    def all(self) -> list[Profile]:
        with self._lock:
            return sorted(self._all.values(), key=lambda p: (p.id != self.first, p.created, p.id))

    def name(self, player: str) -> str:
        return self._all[player].name or i18n.t("player.default")

    def _save(self, p: Profile) -> None:
        d = player_dir(self.data_dir, p.id)
        d.mkdir(parents=True, exist_ok=True)
        write_json_atomic(d / "profile.json", p.model_dump())
        self._all[p.id] = p

    def add(self, name: str, auth: dict | None = None, guest: bool = False, agreed: str | None = None) -> Profile:
        name = clean_name(name)
        with self._lock:
            if len(self._all) >= (self.most or MAX_PROFILES):
                raise ValueError("too many players")
            p = Profile(id=f"p{secrets.token_hex(5)}", name=name, color=COLORS[len(self._all) % len(COLORS)],
                        created=datetime.now().astimezone().isoformat(timespec="seconds"), lang=i18n.get_lang(), auth=auth, guest=guest, agreed=agreed)
            self._save(p)
            return p

    def drop(self, player: str) -> None:
        with self._lock:
            self._all.pop(player, None)

    def change(self, player: str, **new) -> None:
        with self._lock:
            old = self._all[player]
            self._save(old.model_copy(update={"created": old.created or datetime.now().astimezone().isoformat(timespec="seconds")} | new))


@dataclass
class Seat:
    player: str
    token: str
    service: EngineService
    runner: object | None
    used: float = field(default_factory=time.monotonic)


class EngineHub:
    def __init__(self, first: EngineService, token: str, seat_runner):
        """first：程式啟動時的那個引擎，就是預設玩家。seat_runner(service) → PlanRunner 或 None。"""
        self.cfg = first.cfg.rooms
        self.cloud, self._guest_s = first.cfg.cloud.enabled, first.cfg.cloud.guest_hours * 3600
        self._closed = threading.Event()
        self._limits = first.cfg.cloud
        self._gone: dict[str, int] = {}                        # 已刪除的玩家 → 還要再清幾次（有請求可能正在寫檔）
        self._since: dict[tuple, float] = {}
        self._sessions = first.data_dir / first.cfg.recording.dir_name
        self.first = first.cfg.session.subject_id
        self.players = Players(first.data_dir, self.first, first.cfg.cloud.max_profiles if first.cfg.cloud.enabled else None)
        self._profile, self._cli = first.profile, list(first.base_cli)
        self._make = {"source_factory": first.source_factory, "realtime": first.realtime}
        self._laptop_audio = first.audio_enabled
        self._seat_runner = seat_runner
        self._lock = threading.RLock()
        self._tokens = {self.first: token}
        self._path = first.data_dir / "players" / "current.json"
        self.host = self._last_host()
        self._seats: dict[str, Seat] = {}
        self._swept = time.monotonic()
        self.on_stage: set[str] = set()                        # 房間裡正在上場的人
        self._sit(self.first, first, i18n.get_lang())

    def _last_host(self) -> str:
        try:
            player = json.loads(self._path.read_text(encoding="utf-8"))["player"]
            return player if player in self.players else self.first
        except (OSError, ValueError, KeyError, TypeError):
            return self.first

    # ─────────────── 引擎 ───────────────
    def _sit(self, player: str, svc: EngineService, lang: str) -> Seat:
        svc.player, svc.own = player, i18n.Own(lang)
        svc.gate = lambda source: self._gate(player, source)
        svc.audio_enabled = self._laptop_audio and player == self.host
        if player != self.first:                               # 預設玩家沿用原本的位置
            d = player_dir(svc.data_dir, player)
            svc.plans_dir, svc.calib_path = d / "plans", d / "last_standing.json"
        self._seats[player] = Seat(player, self.token(player), svc, self._seat_runner(svc))
        return self._seats[player]

    def get(self, player: str) -> Seat:
        with self._lock:
            seat = self._seats.get(player)
            if seat is None:
                if player not in self.players:
                    raise KeyError(player)
                svc = EngineService(profile=self._profile, cli=[*self._cli, f"session.subject_id={player}"], audio=False, **self._make)
                lang = self.players.get(player).lang
                seat = self._sit(player, svc, lang if lang in i18n.LANGS else i18n.get_lang())
            seat.used = time.monotonic()
            if seat.used - self._swept > 60:
                self._swept = seat.used
                self._sweep()
            return seat

    @staticmethod
    def _busy(seat: Seat) -> bool:
        return seat.service.running or (seat.runner is not None and seat.runner.running)

    def _sweep(self) -> None:
        """收掉閒置的引擎。正在訓練、課表進行中、有頁面或手機連著的都不收。"""
        for p, s in list(self._seats.items()):
            if (p not in (self.first, self.host) and not self._busy(s) and not s.service.watched
                    and time.monotonic() - s.used > self.cfg.idle_s):
                del self._seats[p]

    @staticmethod
    def _uses_laptop(seat: Seat) -> bool:
        """正在用這台筆電的鏡頭（用自己手機的不算）。"""
        s, r = seat.service, seat.runner
        return (s.running and s.status().get("source") != "remote") or (r is not None and r.running and r.run.source != "remote")

    @contextmanager
    def _gate(self, player: str, source: str):
        """名額與鏡頭的檢查，和引擎真的開始是同一步（鎖順序：課表 → 這裡）。"""
        with self._lock:
            if self.cloud and (source != "remote" or player not in self.players):
                raise EngineFull("no camera here, or this player was deleted")
            if source != "remote" and player != self.host:
                raise EngineFull("only the player chosen on this laptop can use its camera")
            if sum(s.service.running for s in self._seats.values()) >= self.cfg.max_players:
                raise EngineFull(f"already {self.cfg.max_players} players training")
            yield

    @property
    def training(self) -> bool:
        with self._lock:
            return any(s.service.running for s in self._seats.values())

    def seats(self) -> list[Seat]:
        with self._lock:
            return list(self._seats.values())

    # ─────────────── 身分 ───────────────
    def token(self, player: str) -> str:
        """手機的通行碼：每次啟動都不同，只在記憶體裡；引擎收掉再建也不變。"""
        with self._lock:
            return self._tokens.setdefault(player, access.new_token())

    def by_token(self, given: str | None) -> str | None:
        found = None
        if given:
            with self._lock:
                for player, token in self._tokens.items():
                    if secrets.compare_digest(given.encode(), token.encode()):
                        found = player
        return found

    def switch(self, player: str) -> bool:
        """本機瀏覽器換成另一位玩家。目前這位正在用筆電鏡頭時不能換；用手機的可以，接下來由新的人用喇叭。"""
        with self._lock:
            if player not in self.players or self._uses_laptop(self.get(self.host)):
                return False
            self.host = player
            self.get(player)
            for s in self._seats.values():
                s.service.audio_enabled = self._laptop_audio and s.player == player
                s.service.muted = s.player != player
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self._path, {"player": player})
        except OSError:
            log.exception("could not remember the current player")
        return True

    def hide(self, player: str) -> bool:
        """從名單移除，不刪任何紀錄。預設玩家、目前選的玩家、連結帳號的、正在訓練的都不動。"""
        with self._lock:
            seat = self._seats.get(player)
            if player in (self.first, self.host) or player not in self.players or self.players.get(player).auth or (seat is not None and self._busy(seat)):
                return False
            self.players.change(player, hidden=True)
            return True

    # ─────────────── 帳號（AU1）───────────────
    def sign_in(self, sub: str, name: str, link: bool, me: str | None = None, agreed: str | None = None) -> str | None:
        """Google 帳號對應的玩家；第一次就建立一位（link：把目前這位還沒連結的玩家接過去）。不能換人時回傳 None。"""
        with self._lock:
            if self.cloud:
                return self._cloud_sign_in(sub, name, link, me, agreed)
            if self._uses_laptop(self.get(self.host)):
                return None
            player = next((p.id for p in self.players.all() if (p.auth or {}).get("google") == sub), None)
            if player is None and link and not self.players.get(self.host).auth:
                player = self.host
                self.players.change(player, auth={"google": sub}, name=self.players.get(player).name or name)
                self._tokens.pop(player, None)                  # 之前掃過 QR 的手機要重新掃
            elif player is None:
                player = self.players.add(name, auth={"google": sub}).id
            return player if self.switch(player) else None

    def _cloud_sign_in(self, sub: str, name: str, link: bool, me: str | None, agreed: str | None) -> str:
        """雲端沒有「目前選的玩家」：只看這個瀏覽器原本是不是訪客。"""
        player = next((p.id for p in self.players.all() if (p.auth or {}).get("google") == sub), None)
        if player is None and link and me is not None and self.players.get(me).guest:
            self.players.change(me, auth={"google": sub}, name=name, guest=False)
            self._tokens.pop(me, None)
            return me
        return player or self.players.add(name, auth={"google": sub}, agreed=agreed).id

    # ─────────────── 刪除資料（DP1）───────────────
    def forget(self, player: str, only_guest: bool = False) -> bool:
        """刪掉這位玩家與他所有的檔案。正在做的那一組會先停；停不下來就回傳 False，什麼都不刪。

        檔案刪不掉時：設定檔已改成過期的訪客，背景執行緒會再試；重開伺服器之後也會。
        """
        if player == self.first or player not in self.players:
            return False
        with self._lock:
            seat = self._seats.get(player)
        if seat is not None:
            if seat.runner is not None and seat.runner.running:
                seat.runner.end()
            seat.service.stop(wait=True, timeout=5)
        with self._lock:
            seat = self._seats.get(player)
            if seat is not None and seat.service.running:
                return False
            if player not in self.players or (only_guest and not self.players.get(player).guest):      # 剛剛連結了 Google
                return False
            self.players.change(player, guest=True, auth=None, name="", created=LONG_AGO)
            self._seats.pop(player, None)
            self._tokens.pop(player, None)
            self.players.drop(player)                          # 從這裡開始不能再開始訓練（見 _gate）
        self._gone[player] = 2
        self._delete_files(player)
        return True

    def _delete_files(self, player: str) -> bool:
        data = self._sessions.parent
        done = [_remove(d, self._sessions) and _remove(data / "reviews" / d.name, data / "reviews") for d in self._recordings_of(player)]
        folder = player_dir(data, player)
        return all(done) and _remove(folder, folder.parent)      # 設定檔最後才刪：前面沒刪完，重開後還找得到

    def _delete_again(self) -> None:
        for player in list(self._gone):
            if self._delete_files(player):
                self._gone[player] -= 1
                if self._gone[player] <= 0:
                    del self._gone[player]

    def stop_abandoned(self) -> int:
        """有人按了開始就關掉頁面：結束那一組，不要一直佔著名額。"""
        now, n, running = time.monotonic(), 0, {}
        for s in self.seats():
            if not s.service.running:
                continue
            key = (s.player, s.service.current_id)
            running[key] = since = self._since.get(key, now)
            if now - max(since, s.service.remote.heard) > self._limits.quiet_set_s or now - since > self._limits.max_set_s:
                n += 1
                if s.runner is not None and s.runner.running:
                    s.runner.end()
                else:
                    s.service.stop(wait=False)
        self._since = running
        return n

    def _recordings_of(self, player: str) -> list[Path]:
        out = []
        for d in self._sessions.glob("*"):
            try:
                owner = (json.loads((d / "meta.json").read_text(encoding="utf-8")).get("session") or {}).get("subject_id")
            except (OSError, ValueError, AttributeError):
                owner = player if f"_{player}_" in d.name else None        # 沒寫完的錄檔：看資料夾名稱
            if owner == player:
                out.append(d)
        return out

    def forget_old_guests(self) -> int:
        n = 0
        for p in self.players.all():
            try:
                old = p.guest and datetime.now().astimezone().timestamp() - datetime.fromisoformat(p.created).timestamp() > self._guest_s
            except ValueError:
                old = p.guest
            n += old and self.forget(p.id, only_guest=True)
        return n

    def keep_clean(self, every_s: float = 15, guests_every: int = 40) -> None:
        """背景執行緒：每 15 秒看有沒有人離開了，每 10 分鐘刪掉過期的訪客。"""
        def work():
            n = 0
            while True:
                try:
                    self.stop_abandoned()
                    if n % guests_every == 0:
                        self._delete_again()
                        self.forget_old_guests()
                except Exception:                              # noqa: BLE001  這一輪失敗就下一輪再試
                    log.exception("cleaning up failed")
                n += 1
                if self._closed.wait(every_s):
                    return
        threading.Thread(target=work, name="guests", daemon=True).start()

    def use_guest(self, instead_of: str | None = None) -> bool:
        """換到一位沒有連結帳號的玩家；都連結了就新增一位。instead_of：只有目前是這位時才換。"""
        with self._lock:
            if instead_of is not None and instead_of != self.host:
                return True
            if self._uses_laptop(self.get(self.host)):
                return False
            free = next((p.id for p in self.players.all() if not p.auth), None) or self.players.add(i18n.t("player.guest")).id
            return self.switch(free)

    def view(self) -> dict:
        """右上角的選單。"""
        rows = [{"id": p.id, "name": self.players.name(p.id), "color": p.color, "google": bool(p.auth)} for p in self.players.all() if not p.hidden or p.id == self.host]
        return {"now": next(r for r in rows if r["id"] == self.host), "all": rows, "locked": self._uses_laptop(self.get(self.host))}


def shutdown(app, timeout: float = 10) -> None:
    """伺服器要關：每一位做到一半的那組記成中斷，下次可以繼續。"""
    seats = [(app.state.runner, app.state.service)] if app.state.hub is None else [(s.runner, s.service) for s in app.state.hub.seats()]
    if app.state.hub is not None:
        app.state.hub._closed.set()
    if getattr(app.state, "rooms", None) is not None:
        app.state.rooms.shutdown()
    for runner, _ in seats:
        if runner is not None:
            runner.shutdown()
    for _, svc in seats:
        svc.stop(wait=False)
    for _, svc in seats:
        svc.stop(wait=True, timeout=timeout)


# ─────────────── 路由（只限本機）───────────────
def _go(back: str) -> RedirectResponse:
    from coach.web.routes import safe_back
    return RedirectResponse(safe_back(back), status_code=303)


@router.post("/api/player/select")
def select(request: Request, player: str = Form(...), back: str = Form("/")):
    hub = request.app.state.hub
    if player not in hub.players:
        raise HTTPException(404)
    if not may_use(request, player):
        return RedirectResponse("/login", status_code=303)
    if not hub.switch(player):
        raise HTTPException(409, i18n.t("player.busy"))
    return _go(back)


@router.post("/api/player/new")
def new(request: Request, name: str = Form(...), back: str = Form("/")):
    hub = request.app.state.hub
    if hub._uses_laptop(hub.get(hub.host)):
        raise HTTPException(409, i18n.t("player.busy"))
    try:
        p = hub.players.add(name)
    except ValueError as e:
        raise HTTPException(422, i18n.t("player.bad_name", n=MAX_NAME)) from e
    hub.switch(p.id)
    return _go(back)


@router.post("/api/player/rename")
def rename(request: Request, name: str = Form(...), back: str = Form("/")):
    hub = request.app.state.hub
    player = me(request)
    if player is None or not may_use(request, player):
        raise LoginRequired
    try:
        hub.players.change(player, name=clean_name(name))
    except ValueError as e:
        raise HTTPException(422, i18n.t("player.bad_name", n=MAX_NAME)) from e
    return _go(back)
