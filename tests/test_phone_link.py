"""v4 W2：手機連線的 QR code 與 tools/tunnel.ps1。"""

import logging
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
import uvicorn
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web.app import create_app
from coach.web.phone_link import clean_url, qr_png

ROOT = Path(__file__).resolve().parents[1]
TUNNEL = "https://demo-words.trycloudflare.com"


def read_qr(png: bytes) -> str:
    """OpenCV 的解碼器大約有 4% 讀不出邊緣完全銳利的圖（通行碼是隨機的，所以會偶發）；像真的鏡頭那樣有一點模糊或轉個方向就讀得到。"""
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    views = (img, cv2.GaussianBlur(img, (5, 5), 0), cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE), cv2.rotate(img, cv2.ROTATE_180))
    return next(filter(None, (cv2.QRCodeDetector().detectAndDecode(v)[0] for v in views)), "")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(audio=False, cli=["features.phone_camera=true", "features.phone_qr=true"])
    yield create_app(svc)
    svc.stop()
    i18n.set_lang("zh_TW")


@pytest.fixture
def local(app):
    with TestClient(app, base_url="http://127.0.0.1:8799") as c:
        yield c


def test_qr_holds_the_link_with_the_token_and_the_token_is_nowhere_else(app, local, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    token = app.state.phone_token
    assert local.get("/api/phone").json() == {"url": None} and local.get("/api/qr").status_code == 409
    r = local.post("/api/phone", json={"url": TUNNEL + "/"})
    assert r.json() == {"url": TUNNEL}
    png = local.get("/api/qr")
    assert read_qr(png.content) == f"{TUNNEL}/cam?k={token}" and png.headers["cache-control"] == "no-store"
    with TestClient(app, base_url=TUNNEL) as phone:                      # 掃到的連結真的打得開
        assert phone.get(read_qr(png.content)).status_code == 200
    seen = [r.text, local.get("/").text, local.get("/variation/sq_std").text, str(capsys.readouterr())]
    seen += [m.getMessage() for m in caplog.records if not m.name.startswith("httpx")]      # httpx 是測試自己的瀏覽器
    assert not any(token in s for s in seen)
    assert local.delete("/api/phone").json() == {"url": None} and local.get("/api/qr").status_code == 409


def test_outside_cannot_read_or_change_the_link(app, local):
    local.post("/api/phone", json={"url": TUNNEL})
    with TestClient(app, base_url=TUNNEL) as c:
        k = {"k": app.state.phone_token}
        assert [c.request(m, p, params=k).status_code for m, p in
                (("GET", "/api/qr"), ("GET", "/api/phone"), ("POST", "/api/phone"), ("DELETE", "/api/phone"))] == [403] * 4
    r = local.post("/api/phone", json={"url": "https://evil.example"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and local.get("/api/phone").json() == {"url": TUNNEL}


@pytest.mark.parametrize("url", ["http://a.trycloudflare.com", "https://", "https://a.com/path", "https://a.com?x=1",
                                 "https://u:p@a.com", "https://127.0.0.1", "javascript:alert(1)", "https://a.com:99999",
                                 "https://a b.com", 'https://a"b.com', "https://[::1]"])
def test_only_plain_https_addresses(local, url):
    with pytest.raises(ValueError):
        clean_url(url)
    assert local.post("/api/phone", json={"url": url}).status_code == 422


def test_quiet_zone_and_long_names():
    long = f"https://{'long-words-' * 5}x.trycloudflare.com/cam?k=abc_DEF-12345678"
    img = cv2.imdecode(np.frombuffer(qr_png(long, scale=6), np.uint8), cv2.IMREAD_GRAYSCALE)
    assert read_qr(qr_png(long)) == long
    assert img[:24].min() == img[-24:].min() == img[:, :24].min() == img[:, -24:].min() == 255 and img[24].min() == 0


def test_panel_only_when_enabled(local, tmp_path, monkeypatch):
    assert "phone-qr" in local.get("/").text and "tunnel.ps1 -Port 8799" in local.get("/").text
    svc = EngineService(audio=False, cli=["features.phone_camera=true"])
    with TestClient(create_app(svc), base_url="http://127.0.0.1") as c:
        assert "phone-qr" not in c.get("/").text and c.get("/api/qr").status_code == 404
    svc.stop()


def test_script_file_format():
    raw = (ROOT / "tools" / "tunnel.ps1").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"api/qr" not in raw


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell script")
def test_script_with_a_fake_cloudflared(app, tmp_path):
    """不開真的 Tunnel：假的 cloudflared 只印出一行網址，等一下就結束。"""
    shell = shutil.which("pwsh") or shutil.which("powershell")
    fake = tmp_path / "cloudflared.cmd"
    fake.write_text("@echo off\necho INF Requesting new quick Tunnel 1>&2\necho INF ^|  https://fake-one.trycloudflare.com  ^| 1>&2\n"
                    "ping -n 4 127.0.0.1 >nul\n", encoding="ascii")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    while not server.started:
        time.sleep(.02)
    try:
        p = subprocess.Popen([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "tunnel.ps1"),
                              "-Port", str(port), "-Cloudflared", str(fake)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        end, seen = time.monotonic() + 40, None
        while seen is None and p.poll() is None and time.monotonic() < end:
            seen = app.state.public_url
            time.sleep(.05)
        out = p.communicate(timeout=40)[0]
        assert seen == "https://fake-one.trycloudflare.com", out
        assert app.state.public_url is None and app.state.phone_token.encode() not in out      # 關掉之後 QR 收起來
    finally:
        server.should_exit = True
        th.join(10)
