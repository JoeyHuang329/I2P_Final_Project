"""Desktop entry point: existing Coach UI in an Edge WebView2 window."""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener


def data_directory() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "BodyweightCoach" / "data"


def configure_runtime() -> Path:
    from coach.core.paths import REPO_ROOT

    # A frozen app must use its bundled, verified models instead of a stale
    # COACH_MODELS_DIR inherited from an earlier source installation.
    if getattr(sys, "frozen", False):
        os.environ["COACH_MODELS_DIR"] = str(REPO_ROOT / "models")
    os.environ.setdefault("COACH_DATA_DIR", str(data_directory()))
    data = Path(os.environ["COACH_DATA_DIR"]).expanduser().resolve()
    data.mkdir(parents=True, exist_ok=True)
    # Seed optional pre-generated voice clips; never overwrite user files.
    seed = REPO_ROOT / "data" / "cache" / "audio"
    if seed.is_dir():
        for clip in seed.rglob("*"):
            if clip.is_file():
                dest = data / "cache" / "audio" / clip.relative_to(seed)
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(clip, dest)
    return data


def reserve_socket() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        return sock
    except BaseException:
        sock.close()
        raise


def run_desktop(smoke_test: bool = False) -> int:
    data = configure_runtime()
    # PyInstaller windowed builds have no console streams.
    log_file = (data.parent / "coach.log").open("a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file
    logging.basicConfig(level=logging.INFO, handlers=[logging.StreamHandler(log_file)])

    import uvicorn
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    from starlette.responses import PlainTextResponse

    from coach import i18n
    from coach.app.engine_service import EngineService
    from coach.web.app import create_app

    svc = EngineService(cli=["run.lang=en"])
    i18n.set_lang("en")
    app = create_app(svc)
    sock = reserve_socket()
    port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @app.middleware("http")
    async def local_requests(request, call_next):
        # Protect the local camera/control API from unrelated web pages.
        origin = request.headers.get("origin")
        if origin and origin != url:
            return PlainTextResponse("Forbidden", status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return PlainTextResponse("Forbidden", status_code=403)
        return await call_next(request)

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                          log_level="warning", log_config=None,
                                          loop="asyncio", http="h11", ws="none",
                                          timeout_graceful_shutdown=3))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    try:
        thread.start()
        deadline = time.monotonic() + 20
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("The local Coach server could not start.")
            time.sleep(0.05)
        if smoke_test:
            # Exercise the actual frozen HTTP server, HTML templates and status endpoint.
            urlopen = build_opener(ProxyHandler({})).open
            for route, marker in [("/", b"ai-setup"), ("/variation/sq_std?battle=1", b"challenge"),
                                  ("/insights", b"ins-grid"), ("/static/battle.js", b"updateBattle"),
                                  ("/planner", b"planner-form"), ("/static/planner.js", b"X-Coach-Plan")]:
                with urlopen(url + route, timeout=15) as response:
                    if response.status != 200 or marker not in response.read():
                        raise RuntimeError("Desktop startup check failed at " + route)
            with urlopen(url + "/api/status", timeout=5) as response:
                assert json.load(response)["state"] == "idle"
            return 0
        import webview
        webview.create_window("Bodyweight Coach V3", url, width=1200, height=800,
                              min_size=(850, 600), text_select=True)
        webview.start(gui="edgechromium", private_mode=True, debug=False)
        return 0
    finally:
        if app.state.runner is not None:
            app.state.runner.shutdown()
        svc.stop(wait=True, timeout=15)
        server.should_exit = True
        if thread.is_alive():
            thread.join(timeout=6)
        sock.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args()
    try:
        return run_desktop(args.smoke_test)
    except Exception:
        import traceback
        details = traceback.format_exc()
        try:
            log_path = data_directory().parent / "coach-startup-error.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(details, encoding="utf-8")
        except OSError:
            log_path = None
        if sys.platform == "win32" and not args.smoke_test:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"Coach could not start.\n\n{details[-1200:]}\n\nLog: {log_path}",
                                           "Coach startup error", 0x10)
        else:
            print(details, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
