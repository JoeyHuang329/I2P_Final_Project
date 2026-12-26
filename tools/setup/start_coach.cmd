@echo off
REM coach v1 one-click start (02 §8). Double-click; the browser opens by itself. Close this window to quit.
cd /d "%~dp0\..\.."
uv run python -m coach.web %*
if errorlevel 1 pause
