"""功能關閉時，它的路由要像不存在一樣（404），連參數檢查都不做。"""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request


def needs(*flags: str):
    """用在路由上：`@router.post(path, dependencies=needs("rooms"))`。"""
    def check(request: Request) -> None:
        features = request.app.state.service.cfg.features
        if not all(getattr(features, f) for f in flags):
            raise HTTPException(404)
    return [Depends(check)]
