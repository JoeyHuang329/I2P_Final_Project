@echo off
REM coach v1 judge mode (06 R1): mouse only, idle 60 s returns home, skeleton-only preview.
cd /d "%~dp0\..\.."
uv run python -m coach.web --profile judge %*
if errorlevel 1 pause
