@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "CI_BUILD="
if /i "%~1"=="--ci" set "CI_BUILD=1"
cd /d "%~dp0"
where uv >nul 2>&1
if errorlevel 1 (
  echo uv is required for building. Install it first from https://docs.astral.sh/uv/.
  goto :fail
)
set "UV_PROJECT_ENVIRONMENT=.venv-build"
set "COACH_MODELS_DIR=%CD%\models"
echo [1/5] Installing project dependencies with Python 3.11...
uv sync --locked --python 3.11 --no-dev || goto :fail
uv pip install --python ".venv-build\Scripts\python.exe" "pyinstaller>=6.12,<7" "pywebview>=5.4,<7" || goto :fail
set "PY=.venv-build\Scripts\python.exe"
echo [2/5] Downloading and verifying pose models...
"%PY%" tools\fetch_models.py --variant all || goto :fail
"%PY%" tools\fetch_models.py --verify || goto :fail
echo [3/5] Packaging desktop application...
"%PY%" -m PyInstaller --noconfirm --clean packaging\BodyweightCoach.spec || goto :fail
echo [4/5] Running packaged startup smoke test...
start "" /wait "dist\BodyweightCoach\BodyweightCoach.exe" --smoke-test
if errorlevel 1 goto :fail
echo [5/5] Creating portable ZIP and optional installer...
if not exist release mkdir release
powershell -NoProfile -Command "Compress-Archive -Path 'dist\BodyweightCoach' -DestinationPath 'release\BodyweightCoach_Portable.zip' -Force" || goto :fail
set "ISCC="
where ISCC.exe >nul 2>&1 && set "ISCC=ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if defined ISCC (
  "%ISCC%" packaging\BodyweightCoach.iss || goto :fail
) else (
  echo Inno Setup 6 not found. Portable app is ready. Install Inno Setup and rerun Build_Installer.bat to create the installer.
)
echo Build complete. Open dist\BodyweightCoach\BodyweightCoach.exe or release\.
if not defined CI_BUILD pause
exit /b 0
:fail
echo Build failed. See the error above and %%LOCALAPPDATA%%\BodyweightCoach\coach-startup-error.log if present.
if not defined CI_BUILD pause
exit /b 1
