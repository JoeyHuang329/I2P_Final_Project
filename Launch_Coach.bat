@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Bodyweight Coach
cd /d "%~dp0"
if not exist "pyproject.toml" (
    echo [ERROR] Place this launcher in the main Fitness Coach folder,
    echo next to pyproject.toml, and run it again.
    pause
    exit /b 1
)
set "UV=uv"
where uv >nul 2>&1
if errorlevel 1 (
    if exist "%USERPROFILE%\.local\bin\uv.exe" (
        set "UV=%USERPROFILE%\.local\bin\uv.exe"
    ) else if exist "%USERPROFILE%\.cargo\bin\uv.exe" (
        set "UV=%USERPROFILE%\.cargo\bin\uv.exe"
    ) else (
        echo [ERROR] uv is not installed or not on PATH.
        echo Install uv or open the folder using your configured terminal.
        pause
        exit /b 1
    )
)
echo Starting Bodyweight Coach...
echo Keep this window open while using the app. Press Ctrl+C to stop it.
"%UV%" run python -m coach.web --lang en
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" (
    echo.
    echo [ERROR] Coach exited with code %RESULT%.
    pause
)
exit /b %RESULT%
