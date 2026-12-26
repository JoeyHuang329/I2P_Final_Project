"""瀏覽器介面（v1 程式碼包 B；D9：FastAPI＋Jinja＋少量 JS）。

    uv run python -m coach.web                    # 鏡頭（laptop_demo）
    uv run python -m coach.web --profile judge    # 評審模式
    uv run python -m coach.web --profile synthetic --no-browser   # 沒有鏡頭時

只聽 127.0.0.1（不會跳防火牆）；執行期不需要網路。
"""
