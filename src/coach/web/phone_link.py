"""手機連線的 QR code（v4 W2；docs/v4/E01 §5）。

`tools/tunnel.ps1` 開好 Tunnel 之後，只把公開網址告訴伺服器；token 由伺服器自己加進 QR，
所以不會出現在 Tunnel 的視窗、任何網址列或紀錄檔。QR 在本機產生，不呼叫外部網站。

這裡的路由都不在 access.py 的對外清單裡：從 Tunnel 進來一律 403。
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from coach.web.access import LOCAL_HOSTS
from coach.web.gate import needs, token_for

router = APIRouter(dependencies=needs("phone_qr"))
QUIET = 4                       # QR 規格要求四周留 4 格空白；OpenCV 只留 2 格
_HOST = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9.-]*[a-z0-9])?")


class Link(BaseModel):
    url: str = Field(max_length=300)


def clean_url(url: str) -> str:
    """只收 `https://主機[:埠]`。手機的瀏覽器只有在 https 才肯開鏡頭。"""
    try:
        u = urlsplit(url.strip())
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        raise ValueError("not a URL") from None
    if (u.scheme != "https" or not _HOST.fullmatch(host) or host in LOCAL_HOSTS or u.username or u.password
            or u.path not in ("", "/") or u.query or u.fragment):
        raise ValueError("expected https://<host>")
    return f"https://{host}" + (f":{port}" if port else "")


def qr_png(text: str, scale: int = 8) -> bytes:
    p = cv2.QRCodeEncoder_Params()
    p.correction_level = cv2.QRCODE_ENCODER_CORRECT_LEVEL_M
    m = cv2.QRCodeEncoder_create(p).encode(text)
    rows, cols = np.where(m < 128)
    m = np.pad(m[rows.min():rows.max() + 1, cols.min():cols.max() + 1], QUIET, constant_values=255)
    return cv2.imencode(".png", cv2.resize(m, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST))[1].tobytes()


@router.get("/api/phone")
def status(request: Request):
    return {"url": request.app.state.public_url}


@router.post("/api/phone")
def set_link(request: Request, link: Link):
    try:
        request.app.state.public_url = clean_url(link.url)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return status(request)


@router.delete("/api/phone")
def forget_link(request: Request):
    request.app.state.public_url = None
    return status(request)


@router.get("/api/qr")
def qr(request: Request):
    s = request.app.state
    if s.public_url is None:
        raise HTTPException(409, "no public address yet; run tools/tunnel.ps1")
    return Response(qr_png(f"{s.public_url}/cam?k={token_for(request)}"), media_type="image/png",
                    headers={"cache-control": "no-store"})
