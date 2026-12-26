"""每個請求共用的判斷：功能有沒有打開、這是哪一位玩家。

svc_for／runner_for：這個請求要用哪一個引擎（v4 HUB1；docs/v4/E14 §2）。
features.players 關閉時就是唯一的那一個。
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from starlette.requests import HTTPConnection

from coach.web import access


def needs(*flags: str):
    """用在路由上：`@router.post(path, dependencies=needs("rooms"))`。

    功能關閉時，它的路由要像不存在一樣（404），連參數檢查都不做。
    """
    def check(request: Request) -> None:
        features = request.app.state.service.cfg.features
        if not all(getattr(features, f) for f in flags):
            raise HTTPException(404)
    return [Depends(check)]


class LoginRequired(HTTPException):
    """這位玩家連結了 Google 帳號，而這個瀏覽器沒有登入他。"""

    def __init__(self):
        super().__init__(403, "sign in first")


def auth_of(app):
    """AU1：features.google_login 打開而且設定了 client ID 才有。"""
    return getattr(app.state, "auth", None)


def may_use(conn: HTTPConnection, player: str) -> bool:
    """這個瀏覽器可以看這位玩家的東西嗎。沒有連結帳號的玩家照舊，誰坐在筆電前都可以選。"""
    auth, hub = auth_of(conn.app), hub_of(conn.app)
    return auth is None or not hub.players.get(player).auth or auth.player_of(conn) == player


def hub_of(app):
    return getattr(app.state, "hub", None)


def me(conn: HTTPConnection) -> str | None:
    """網頁現在是哪一位玩家：本機 = 目前選的玩家；雲端 = 登入的人（沒登入是 None）。"""
    hub = hub_of(conn.app)
    if not hub.cloud:
        return hub.host
    player = auth_of(conn.app).player_of(conn)
    return player if player is not None and player in hub.players else None


def check_source(conn: HTTPConnection, source: str) -> None:
    """雲端的伺服器沒有鏡頭，只收使用者自己裝置送來的骨架。"""
    if conn.app.state.service.cfg.cloud.enabled and source != "remote":
        raise HTTPException(400, "only the camera of your own device works here")


def go(conn: HTTPConnection, page: str) -> str:
    """雲端：按「用這台裝置的鏡頭」開始的人，直接到鏡頭頁。"""
    return "/my-camera" if conn.app.state.service.cfg.cloud.enabled and conn.query_params.get("here") == "1" else page


def public_url(conn: HTTPConnection) -> str | None:
    """手機要連的網址：Tunnel 的，或雲端這個網站自己的。"""
    if not conn.app.state.service.cfg.cloud.enabled:
        return conn.app.state.public_url
    from coach.web.phone_link import clean_url
    try:
        return clean_url(f"https://{conn.headers.get('host', '')}")
    except ValueError:
        return None


def seat_for(conn: HTTPConnection):
    """本機瀏覽器 = 目前選的玩家；手機 = 網址裡的 token 對應的玩家。其他一律拒絕。"""
    hub = hub_of(conn.app)
    if hub.cloud:
        player = hub.by_token(conn.query_params.get("k")) if conn.url.path in access.TOKEN_PATHS else me(conn)
        if player is None or player not in hub.players:
            raise LoginRequired
        return hub.get(player)
    given = conn.query_params.get("k") if conn.url.path in access.TOKEN_PATHS else None
    player = hub.by_token(given)
    if player is None:
        if not access.is_local(conn.headers):
            raise HTTPException(403)
        player = hub.host
        # 房間裡輪到連結帳號的人上場時，大螢幕仍要看得到畫面
        if not may_use(conn, player) and not (conn.url.path == "/stream.mjpg" and player in hub.on_stage):
            raise LoginRequired
    return hub.get(player)


def svc_for(conn: HTTPConnection):
    return conn.app.state.service if hub_of(conn.app) is None else seat_for(conn).service


def still(conn: HTTPConnection, svc) -> bool:
    """開著的串流還可以繼續嗎：登出、到期、換人之後就要停。"""
    if hub_of(conn.app) is None:
        return True
    try:
        return svc_for(conn) is svc
    except HTTPException:
        return False


def runner_for(conn: HTTPConnection):
    return conn.app.state.runner if hub_of(conn.app) is None else seat_for(conn).runner


def token_for(conn: HTTPConnection) -> str:
    """這位玩家的手機通行碼。"""
    return conn.app.state.phone_token if hub_of(conn.app) is None else hub_of(conn.app).token(seat_for(conn).player)


def expected_token(conn: HTTPConnection, given: str | None) -> str:
    """access.allowed 要拿來比對的 token。"""
    hub = hub_of(conn.app)
    player = None if hub is None else hub.by_token(given)
    return conn.app.state.phone_token if player is None else hub.token(player)


def anyone_training(app) -> bool:
    """本機 AI、整理檢討影片都很吃資源：任何一位玩家在訓練時都不做。"""
    return app.state.service.running if hub_of(app) is None else hub_of(app).training


def same_player_cookie(app, token: str | None) -> str | None:
    """加入頁記在手機上的通行碼對應的玩家；認不得就是 None。"""
    return hub_of(app).by_token(token)
