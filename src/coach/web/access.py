"""誰可以打開哪一頁（v4 W1；docs/v4/E01 §3）。

伺服器只聽本機，但 Cloudflare Tunnel 會把整個服務放到公開網址上。所以：

* 本機 Host（127.0.0.1／localhost）：照舊，全部頁面都能用。
* 其他 Host（Tunnel、區網 IP）：只開放手機鏡頭需要的那幾個路徑，其餘一律 403；
  /cam 與 /ws/cam 還要帶每次啟動隨機產生的 token。W3 再逐頁開放。

「本機」看的是 Host 標頭，並且不能帶有代理加上的標頭——經 Tunnel 進來的連線，
來源 IP 也是 127.0.0.1，不能拿來判斷。
"""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from urllib.parse import urlsplit

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
PROXY_HEADERS = ("cf-ray", "cf-connecting-ip", "forwarded", "x-forwarded-for", "x-forwarded-host")
POSE_MODELS = ("pose_landmarker_full.task", "pose_landmarker_lite.task")
VENDOR = "/static/vendor/mediapipe"
TOKEN_PATHS = {"/cam", "/ws/cam"}
# 逐檔列出而不是用前綴：前綴會連帶放行同一資料夾之後新增的檔案
ASSET_PATHS = {"/static/cam.js", "/static/cam.css", "/static/explain.js", "/static/explain.css", f"{VENDOR}/vision_bundle.mjs",
               f"{VENDOR}/wasm/vision_wasm_internal.js", f"{VENDOR}/wasm/vision_wasm_internal.wasm",
               *(f"/models/{m}" for m in POSE_MODELS)}


def new_token() -> str:
    return secrets.token_urlsafe(12)


def hostname(netloc: str) -> str:
    try:
        return (urlsplit(f"//{netloc}").hostname or "").lower()
    except ValueError:
        return ""


def is_local(headers: Mapping[str, str]) -> bool:
    return (hostname(headers.get("host", "")) in LOCAL_HOSTS
            and not any(h in headers for h in PROXY_HEADERS))


def same_origin(headers: Mapping[str, str], scheme: str) -> bool:
    """Origin 標頭是否就是這個網站自己。

    Tunnel 在 Cloudflare 端終止 TLS：瀏覽器的 Origin 是 https，伺服器看到的可能是 http。
    所以非本機 Host 只比對主機與埠；本機維持連協定一起比對。
    """
    try:
        o = urlsplit(headers.get("origin", ""))
    except ValueError:
        return False
    host = headers.get("host", "").lower()
    if o.scheme not in ("http", "https") or not host or o.netloc.lower() != host:
        return False
    return not is_local(headers) or o.scheme == {"ws": "http", "wss": "https"}.get(scheme, scheme)


def allowed(path: str, headers: Mapping[str, str], token: str, given: str | None,
            phone_camera: bool) -> bool:
    if is_local(headers):
        return True
    if not phone_camera:
        return False
    if path in TOKEN_PATHS:
        return secrets.compare_digest((given or "").encode(), token.encode())
    return path in ASSET_PATHS
