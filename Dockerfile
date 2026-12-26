# 雲端版的映像（v4 DP1；docs/v4/E15 §4.4）。由 Google 的 Cloud Build 建立，筆電不需要 Docker。
# 要送上去的檔案列在 .gcloudignore；部署用 tools/deploy_cloud.ps1。
FROM ghcr.io/astral-sh/uv:0.12.5 AS uv
FROM python:3.11-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
# libgl1、libglib2.0-0：OpenCV；libportaudio2：sounddevice 載入時要找得到（雲端不出聲）
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libportaudio2 && rm -rf /var/lib/apt/lists/*
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PYTHONUTF8=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src src
COPY catalog catalog
COPY knowledge knowledge
COPY i18n i18n
COPY config config
COPY models models
RUN uv sync --locked --no-dev
# 語音檔放在唯讀的映像裡，不放在使用者資料的 bucket
COPY data/cache/audio /app/voice
RUN useradd --uid 10001 --create-home coach && mkdir -p /data && chown coach /data
USER coach
ENV COACH_DATA_DIR=/data
CMD ["/app/.venv/bin/python", "-m", "coach.web", "--profile", "cloud", "--no-browser", "--set", "audio.cache_dir=/app/voice"]
