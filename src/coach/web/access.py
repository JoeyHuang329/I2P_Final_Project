"""誰可以打開哪一頁（v4 W1；docs/v4/E01 §3）。

伺服器只聽本機，但 Cloudflare Tunnel 會把整個服務放到公開網址上。所以：

* 本機 Host（127.0.0.1／localhost）：照舊，全部頁面都能用。
* 其他 Host（Tunnel、區網 IP）：只開放手機鏡頭需要的那幾個路徑，其餘一律 403；
  /cam 與 /ws/cam 還要帶每次啟動隨機產生的 token。W3 再逐頁開放。

「本機」看的是 Host 標頭，並且不能帶有代理加上的標頭——經 Tunnel 進來的連線，
來源 IP 也是 127.0.0.1，不能拿來判斷。
"""

from __future__ import annotations

import re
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


# ─────────────── 每一條路由是給誰的（docs/v4/E14 §2.4）───────────────
# 新增頁面時一定要放進其中一類，漏了 tests/test_hub.py 會失敗。
#   PUBLIC  不屬於任何人的檔案；手機功能打開時，從 Tunnel 也拿得到（逐檔列在 ASSET_PATHS）
#   PLAYER  顯示或改變某位玩家的東西：一定要用 gate.svc_for／runner_for，錄檔要用 svc.owns 檢查
#   LOCAL   這台筆電本身的設定，只有本機瀏覽器能用
ROUTES = {
    "PUBLIC": {"/api/alive", "/static", "/models/{name}", "/join/{code}", "/voice/{lang}/{cue_id}.wav"},
    "PLAYER": {"/", "/exercise/{ex}", "/variation/{vid}", "/live", "/rest", "/planner", "/insights", "/summary/{sid}", "/review/{sid}",
               "/cam", "/ws/cam", "/events", "/stream.mjpg",
               "/api/start", "/api/stop", "/api/replay", "/api/status", "/api/lang", "/api/relock", "/api/skip-setup", "/api/calibrate",
               "/api/insights/{sid}", "/api/coach-analysis/{sid}", "/api/workout-plan", "/api/progress/undo",
               "/api/plan/activate", "/api/plan/start", "/api/plan/resume", "/api/plan/skip-rest", "/api/plan/stop-set", "/api/plan/end",
               "/api/review/{sid}", "/api/review/{sid}/frame/{idx}.jpg", "/api/review/{sid}/video.webm", "/api/qr",
               "/my-camera", "/coach-chat", "/api/chat/say", "/api/chat/option", "/api/chat/adjust", "/api/chat/swap", "/api/chat/new", "/api/chat/start", "/api/chat/save"},
    "LOCAL": {"/health", "/openapi.json", "/api/ai-setup", "/api/phone",
              "/api/player/select", "/api/player/new", "/api/player/rename", "/login", "/auth/google", "/auth/guest", "/auth/logout", "/auth/delete",
              "/rooms", "/api/rooms/remove", "/api/room/{code}/view/{player}.mjpg", "/room/{code}", "/api/rooms", "/api/room/{code}", "/api/room/{code}/qr", "/api/room/{code}/member", "/api/room/{code}/{action}"},
}


# ─────────────── 雲端（DP1；docs/v4/E15 §4.2）───────────────
# 沒有「本機」這種身分：Host 寫 localhost 也一樣。能開的是 PLAYER 頁面（只看得到自己的）加上帳號頁。
CLOUD_EXTRA = {"/login", "/auth/google", "/auth/guest", "/auth/logout", "/auth/delete", "/api/player/rename", "/api/alive"}
CLOUD_NEVER = {"/api/replay", "/api/skip-setup", "/api/relock", "/api/calibrate", "/review/{sid}",
               "/api/review/{sid}", "/api/review/{sid}/frame/{idx}.jpg", "/api/review/{sid}/video.webm"}
CLOUD = re.compile("|".join(re.sub(r"\\{\w+\\}", "[^/]+", re.escape(p)) for p in sorted((ROUTES["PLAYER"] - CLOUD_NEVER) | CLOUD_EXTRA)))


VOICE = re.compile(r"/voice/[A-Za-z_]{2,5}/cue_[a-z0-9_]{1,60}\.wav")      # PA1；哪些檔案存在由路由再查一次
VOICE_JS = "/static/voice.js"
JOIN = re.compile(r"/join/[A-Za-z0-9]{4}")            # 房間功能打開時才對外開放；次數限制在 web/rooms.py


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


def is_https(conn) -> bool:
    """瀏覽器看到的是不是 https。雲端平台在前面終止 TLS，伺服器自己收到的是 http。"""
    return conn.headers.get("x-forwarded-proto", conn.url.scheme).split(",")[0].strip() in ("https", "wss")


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
            phone_camera: bool, rooms: bool = False, voice: bool = False, cloud: bool = False) -> bool:
    if cloud:
        if path in TOKEN_PATHS:
            return secrets.compare_digest((given or "").encode(), token.encode())
        return (path in ASSET_PATHS or CLOUD.fullmatch(path) is not None or path.startswith("/static/")
                or (voice and VOICE.fullmatch(path) is not None))
    if is_local(headers):
        return True
    if not phone_camera:
        return False
    if path in TOKEN_PATHS:
        return secrets.compare_digest((given or "").encode(), token.encode())
    return path in ASSET_PATHS or (rooms and JOIN.fullmatch(path) is not None) \
        or (voice and (path == VOICE_JS or VOICE.fullmatch(path) is not None))
