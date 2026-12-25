"""uv run python -m coach.web [--profile judge] [--set KEY=VALUE ...] [--port 8765] [--no-browser]"""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m coach.web")
    ap.add_argument("--profile")
    ap.add_argument("--set", dest="cli", nargs="*", default=[], metavar="KEY=VALUE")
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--lang", choices=["zh_TW", "en"])
    a = ap.parse_args(argv)

    import uvicorn

    from coach import i18n
    from coach.app.engine_service import EngineService
    from coach.web.app import create_app

    svc = EngineService(profile=a.profile, cli=a.cli)
    i18n.set_lang(a.lang or svc.cfg.run.lang)
    app = create_app(svc)
    w = svc.cfg.web
    port = a.port or w.port
    url = f"http://{w.host}:{port}/"
    print(f"[web] {url}  profile={svc.cfg.run.profile} source={svc.cfg.source.kind}  (Ctrl+C to quit)")
    if svc.cfg.features.phone_qr:                    # token 只在 QR 裡，不印出來
        print(f"[cam] phone page: run `pwsh tools/tunnel.ps1 -Port {port}`, then scan the QR code on the home page")
    elif svc.cfg.features.phone_camera:
        print(f"[cam] phone page: https://<your-tunnel>.trycloudflare.com/cam?k={app.state.phone_token}\n"
              f"      tunnel:     cloudflared tunnel --url http://127.0.0.1:{port}\n"
              "      (the k= token changes every time this server restarts)")
    if w.open_browser and not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    try:
        uvicorn.run(app, host=w.host, port=port, log_level="warning", ws_max_size=65536)
    finally:
        if app.state.runner is not None:
            app.state.runner.shutdown()          # 做到一半的那組記成中斷，下次可以繼續
        svc.stop(wait=True, timeout=10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
