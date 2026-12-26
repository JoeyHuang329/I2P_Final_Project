@echo off
setlocal
cd /d "%~dp0"
if not exist dist\BodyweightCoach\BodyweightCoach.exe (
  echo Run Build_Windows.bat first.
  pause
  exit /b 1
)
set "ISCC="
where ISCC.exe >nul 2>&1 && set "ISCC=ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo Install Inno Setup 6 from https://jrsoftware.org/isinfo.php then rerun.
  pause
  exit /b 1
)
"%ISCC%" packaging\BodyweightCoach.iss
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
