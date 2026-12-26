"""Google 登入（v4 AU1；docs/v4/E15 §2）。

瀏覽器向 Google 拿 ID token，送到 POST /auth/google；這裡驗證後建立自己的登入狀態。
* 只存 Google 的 `sub`（帳號的固定編號）與顯示名稱。不存 email、大頭照，也不把它們寫進紀錄。
* 登入狀態是隨機 32 bytes：瀏覽器拿到原文（HttpOnly cookie），伺服器只存雜湊。
* 連結了 Google 的玩家，沒登入的瀏覽器看不到他的紀錄（gate.seat_for）。
* 沒有設定 client ID 時整個功能等於不存在。Tunnel 的網址每次不同，Google 不接受，所以只有本機頁面能登入。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.requests import HTTPConnection

from coach import i18n
from coach.recording.recorder import write_json_atomic
from coach.web import access
from coach.web.gate import LoginRequired, auth_of, me


def _exists(request: Request) -> None:
    if auth_of(request.app) is None:                           # 沒打開或沒設定：和不存在一樣，連參數都不檢查
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(_exists)])
log = logging.getLogger("coach.auth")
COOKIE, CSRF = "coach_session", "coach_csrf"
MAX_SESSIONS = 2000
SKEW_S = 10                      # 筆電的時鐘可以差這麼多秒
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{5,100}\.apps\.googleusercontent\.com")
GSI = "https://accounts.google.com/gsi/"
# developers.google.com/identity/gsi/web/guides/get-google-api-clientid（2026-12-26 查證）
LOGIN_HEADERS = {
    "Content-Security-Policy": (f"default-src 'self'; script-src 'self' {GSI}client; frame-src {GSI}; connect-src 'self' {GSI}; "
                                f"style-src 'self' 'unsafe-inline' {GSI}style; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),
    "Referrer-Policy": "no-referrer-when-downgrade",
    "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
    "Cache-Control": "no-store"}


def client_id(cfg) -> str:
    """設定檔或環境變數裡的 client ID；沒有或格式不對就是空字串。"""
    given = (os.environ.get("COACH_GOOGLE_CLIENT_ID") or cfg.auth.google_client_id or "").strip()
    if given and not CLIENT_ID.fullmatch(given):
        log.warning("ignoring a Google client ID that does not end in .apps.googleusercontent.com")
        return ""
    return given


def verify(token: str, audience: str, transport=None) -> dict:
    """向 Google 的公開金鑰驗證簽章、期限、aud 與 iss。不合格就丟 ValueError。"""
    from google.auth.exceptions import GoogleAuthError
    from google.oauth2 import id_token
    if transport is None:
        from google.auth.transport.requests import Request as Transport
        transport = Transport()
    try:
        return id_token.verify_oauth2_token(token, transport, audience, clock_skew_in_seconds=SKEW_S)
    except GoogleAuthError as e:                              # iss 不對、金鑰拿不到
        raise ValueError(str(e)) from e


class Auth:
    """登入狀態。verify 可以換成假的（測試不連 Google）。"""

    def __init__(self, folder: Path, google: str, days: float, verify=verify, clock=time.time):
        self.path, self.google, self.life_s, self.verify, self.clock = folder / "sessions.json", google, days * 86400, verify, clock
        self._lock = threading.Lock()
        self._all: dict[str, dict] = {}
        try:
            for k, v in json.loads(self.path.read_text(encoding="utf-8")).items():
                if isinstance(v["player"], str) and float(v["until"]) > clock():
                    self._all[str(k)] = {"player": v["player"], "until": float(v["until"])}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            log.warning("everybody has to sign in again: %s", e.__class__.__name__)

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def _save(self) -> None:
        now = self.clock()
        self._all = {k: v for k, v in self._all.items() if v["until"] > now}
        while len(self._all) > MAX_SESSIONS:
            del self._all[min(self._all, key=lambda k: self._all[k]["until"])]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.path, self._all)
        except OSError:
            log.exception("could not save the sign-ins")

    def forget(self, player: str) -> None:
        with self._lock:
            self._all = {k: v for k, v in self._all.items() if v["player"] != player}
            self._save()

    def open(self, player: str, life_s: float | None = None) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._all[self._key(token)] = {"player": player, "until": self.clock() + (life_s or self.life_s)}
            self._save()
        return token

    def close(self, token: str | None) -> None:
        with self._lock:
            if token and self._all.pop(self._key(token), None):
                self._save()

    def player_of(self, conn: HTTPConnection) -> str | None:
        """這個瀏覽器登入的是哪一位玩家。"""
        token = conn.cookies.get(COOKIE)
        if not token:
            return None
        with self._lock:
            s = self._all.get(self._key(token))
        return s["player"] if s is not None and s["until"] > self.clock() else None


def give_session(r, request: Request, auth: Auth, player: str, life_s: float | None = None) -> None:
    auth.close(request.cookies.get(COOKIE))                    # 換帳號：舊的登入狀態馬上失效
    r.set_cookie(COOKIE, auth.open(player, life_s), max_age=int(life_s or auth.life_s), httponly=True, samesite="lax", secure=access.is_https(request), path="/")


# ─────────────── 頁面 ───────────────
def login_page(request: Request, status: int = 200, error: str = "") -> HTMLResponse:
    auth, hub = auth_of(request.app), request.app.state.hub
    csrf = request.cookies.get(CSRF) or ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", csrf):
        csrf = secrets.token_urlsafe(32)
    port = request.url.port
    who = me(request)
    host = hub.players.get(who) if who is not None else None
    r = request.app.state.templates.TemplateResponse(request, "login.html", {
        "client_id": auth.google, "csrf": csrf, "error": error, "signed_in": host is not None and auth.player_of(request) == who and bool(host.auth or hub.cloud),
        "guest": host is not None and host.guest, "name": hub.players.name(who) if host is not None else "",
        "can_link": host is not None and (host.guest if hub.cloud else not host.auth), "hours": f"{request.app.state.service.cfg.cloud.guest_hours:g}",
        # Google 只接受 localhost，不接受 127.0.0.1
        "use_localhost": f"http://localhost{f':{port}' if port else ''}/login" if not hub.cloud and access.hostname(request.headers.get("host", "")) != "localhost" else ""},
        status_code=status, headers=LOGIN_HEADERS)
    r.set_cookie(CSRF, csrf, max_age=3600, httponly=True, samesite="strict", secure=access.is_https(request), path="/")
    return r


@router.get("/login", response_class=HTMLResponse)
def login(request: Request):
    return login_page(request)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _name(claims: dict) -> str:
    from coach.web.hub import MAX_NAME, clean_name
    for given in (claims.get("name"), claims.get("given_name")):
        try:
            return clean_name(" ".join(str(given or "").split())[:MAX_NAME])
        except ValueError:
            continue
    return i18n.t("login.no_name")


@router.post("/auth/google")
def google(request: Request, credential: str = Form(..., max_length=8192), csrf: str = Form(..., max_length=100), link: bool = Form(False),
           agree: bool = Form(False)):
    auth, hub = auth_of(request.app), request.app.state.hub
    cookie = request.cookies.get(CSRF) or ""
    if not cookie or not secrets.compare_digest(cookie.encode(), csrf.encode()):
        raise HTTPException(403, "bad csrf token")
    if hub.cloud and not agree:
        return login_page(request, 400, i18n.t("cloud.agree_first"))
    try:
        claims = auth.verify(credential, auth.google)
        sub = claims["sub"]
        if not isinstance(sub, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", sub):
            raise ValueError("bad sub")
        if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), cookie.encode()):      # token 是為這個瀏覽器簽的，不是撿來的
            raise ValueError("bad nonce")
    except Exception as e:                                     # noqa: BLE001  過期、簽章不對、連不上 Google：都是登入失敗
        log.warning("sign-in refused: %s", e.__class__.__name__)          # 訊息裡可能有 token 的內容，不寫出來
        return login_page(request, 401, i18n.t("login.failed"))
    try:
        player = hub.sign_in(sub, _name(claims), link, me(request), _now())
    except ValueError:
        return login_page(request, 409, i18n.t("login.full"))
    if player is None:
        return login_page(request, 409, i18n.t("player.busy"))
    r = RedirectResponse("/", status_code=303)
    give_session(r, request, auth, player)
    r.delete_cookie(CSRF, path="/")
    return r


@router.post("/auth/guest")
def guest(request: Request, agree: bool = Form(False)):
    """不登入：換到一位沒有連結 Google 的玩家。雲端：每個人都是新的訪客，時間到就刪除。"""
    hub = request.app.state.hub
    if hub.cloud:
        if me(request) is not None:
            return RedirectResponse("/", status_code=303)
        if not agree:
            return login_page(request, 400, i18n.t("cloud.agree_first"))
        try:
            player = hub.players.add(i18n.t("player.guest"), guest=True, agreed=_now()).id
        except ValueError:
            return login_page(request, 409, i18n.t("cloud.full"))
        r = RedirectResponse("/", status_code=303)
        give_session(r, request, auth_of(request.app), player, hub._guest_s)
        return r
    try:
        if not request.app.state.hub.use_guest():
            return login_page(request, 409, i18n.t("player.busy"))
    except ValueError:
        return login_page(request, 409, i18n.t("login.full"))
    return RedirectResponse("/", status_code=303)


@router.post("/auth/logout")
def logout(request: Request):
    auth, hub = auth_of(request.app), request.app.state.hub
    mine = auth.player_of(request)
    try:
        if mine is not None and not hub.cloud and not hub.use_guest(instead_of=mine):
            return login_page(request, 409, i18n.t("player.busy"))
    except ValueError:
        pass                                                   # 沒有名額給訪客：照樣登出，畫面會停在登入頁
    auth.close(request.cookies.get(COOKIE))
    r = RedirectResponse("/", status_code=303)
    r.delete_cookie(COOKIE, path="/")
    return r


@router.post("/auth/delete")
def delete(request: Request, sure: bool = Form(False)):
    """雲端：刪除我的資料。"""
    auth, hub = auth_of(request.app), request.app.state.hub
    if not hub.cloud:
        raise HTTPException(404)
    player = me(request)
    if player is None:
        raise LoginRequired
    if not sure:
        return login_page(request, 400, i18n.t("cloud.delete_sure"))
    if not hub.forget(player):
        return login_page(request, 409, i18n.t("cloud.delete_busy"))
    auth.forget(player)
    r = RedirectResponse("/login", status_code=303)
    r.delete_cookie(COOKIE, path="/")
    return r


def login_required(request: HTTPConnection, exc: LoginRequired):
    """頁面：直接顯示登入頁（雲端：轉到登入頁）；API：403。"""
    if request.app.state.service.cfg.cloud.enabled and request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/login", status_code=303)
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return login_page(request, 403, i18n.t("login.needed"))
    return HTMLResponse("Forbidden", status_code=403)
