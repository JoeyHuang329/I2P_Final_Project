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


def hub_of(app):
    return getattr(app.state, "hub", None)


def seat_for(conn: HTTPConnection):
    """本機瀏覽器 = 目前選的玩家；手機 = 網址裡的 token 對應的玩家。其他一律拒絕。"""
    hub = hub_of(conn.app)
    given = conn.query_params.get("k") if conn.url.path in access.TOKEN_PATHS else None
    player = hub.by_token(given)
    if player is None:
        if not access.is_local(conn.headers):
            raise HTTPException(403)
        player = hub.host
    return hub.get(player)


def svc_for(conn: HTTPConnection):
    return conn.app.state.service if hub_of(conn.app) is None else seat_for(conn).service


def runner_for(conn: HTTPConnection):
    return conn.app.state.runner if hub_of(conn.app) is None else seat_for(conn).runner


def token_for(conn: HTTPConnection) -> str:
    """這位玩家的手機通行碼。"""
    return conn.app.state.phone_token if hub_of(conn.app) is None else seat_for(conn).token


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
