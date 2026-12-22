@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Bodyweight Coach
pushd "%~dp0" || exit /b 1
for %%F in (pyproject.toml uv.lock tools\fetch_models.py models\models.lock.json src\coach\web\__main__.py) do if not exist "%%F" goto incomplete
set "PYTHONUTF8=1"
set "UV_PROJECT_ENVIRONMENT=%CD%\.venv"
set "PY=%CD%\.venv\Scripts\python.exe"
echo [1/3] Checking uv...
call :finduv
if defined UVEXE goto sync
where.exe winget.exe >nul 2>&1
if errorlevel 1 goto nowinget
choice /C YN /M "Coach needs uv. Install it for your Windows account with WinGet"
if errorlevel 2 goto cancel
if not errorlevel 1 goto cancel
winget.exe install --id astral-sh.uv --exact --source winget --scope user
if errorlevel 1 goto uvfailed
call :finduv
if not defined UVEXE goto uvfailed

:sync
echo [2/3] Checking Python 3.11 and Coach dependencies...
"%UVEXE%" sync --locked --python 3.11 --no-dev --inexact --offline >nul 2>&1
if not errorlevel 1 goto model
echo Downloading required packages. First setup may take several minutes.
"%UVEXE%" sync --locked --python 3.11 --no-dev --inexact
if errorlevel 1 goto syncfailed

:model
echo [3/3] Checking the full pose model...
"%PY%" tools\fetch_models.py --variant full --verify >nul 2>&1
if not errorlevel 1 goto launch
"%PY%" tools\fetch_models.py --variant full
if errorlevel 1 goto modelfailed

:launch
echo Starting Coach in English. Keep this window open. Press Ctrl+C to stop.
echo If your browser does not open, use the local address printed below.
"%PY%" -m coach.web --lang en
if errorlevel 1 goto appfailed
popd
exit /b 0

:finduv
set "UVEXE="
for %%U in (uv.exe) do set "UVEXE=%%~$PATH:U"
if defined UVEXE exit /b 0
for %%U in ("%USERPROFILE%\.local\bin\uv.exe" "%USERPROFILE%\.cargo\bin\uv.exe" "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" "%LOCALAPPDATA%\Programs\uv\uv.exe") do if exist "%%~U" set "UVEXE=%%~U"
if defined UVEXE exit /b 0
for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\astral-sh.uv_*") do if exist "%%~fD\uv.exe" set "UVEXE=%%~fD\uv.exe"
exit /b 0

:incomplete
echo Extract the complete V2 project and put this file next to pyproject.toml.
goto fail
:nowinget
echo Install or update App Installer in Microsoft Store, then reopen this launcher.
echo Alternatively, install uv from https://docs.astral.sh/uv/getting-started/installation/
goto fail
:uvfailed
echo Could not start uv. If WinGet finished installing, reopen this launcher.
echo Otherwise check the WinGet message above and your internet connection.
goto fail
:syncfailed
echo Setup failed. Check your internet connection and the uv error above.
goto fail
:modelfailed
echo The pose model could not be downloaded or verified. Check the message above.
echo For a checksum mismatch, move pose_landmarker_full.task out of your models folder and retry.
goto fail
:appfailed
echo Coach stopped unexpectedly. Check the error above.
goto fail
:cancel
echo Setup cancelled.
popd
exit /b 1
:fail
popd
pause
exit /b 1
