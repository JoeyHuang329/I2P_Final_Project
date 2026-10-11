<#
.SYNOPSIS
  W0 一鍵初始化（Windows 原生 PowerShell）。可重複執行（idempotent）。v2（W1 修正）

.DESCRIPTION
  1. 用 winget 安裝 Git、uv、VC++ 執行階段（-SkipWinget 跳過）
  2. 偵測 Smart App Control（SAC）。SAC 開啟時改用 python.org 的「已簽章」Python 3.11，
     因為 uv 下載的 Python 其 _ssl / libssl DLL 沒有簽章，會被 SAC 擋下
     （症狀：urllib 'unknown url type: https'、os error 4551「應用程式控制原則已封鎖此檔案」）
  3. 設定使用者環境變數（D 槽）、Git 全域設定
  4. 依 uv.lock 建 .venv，並驗證 ssl / cv2 / mediapipe 可以 import
  5. 下載 MediaPipe 模型（Python 失敗時自動改用系統 curl.exe）
  6. 測試（一律 'python -m pytest'：不經過 .venv\Scripts\pytest.exe 這種未簽章啟動器）

.PARAMETER PythonSource
  auto（預設）：SAC 開啟 → system；否則 → uv
  system：用 python.org 的 Python 3.11（winget: Python.Python.3.11）
  uv：用 uv 下載的 Python

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1
  .\tools\setup\bootstrap.ps1 -Root D:\proj -SkipWinget -PythonSource system
#>
[CmdletBinding()]
param(
    [string]$Root = "D:\proj",
    [ValidateSet("auto", "system", "uv")][string]$PythonSource = "auto",
    [switch]$SkipWinget,
    [switch]$SkipModels
)

# "Continue"：Windows PowerShell 5.1 在 EAP=Stop 時，只要原生指令（git/uv）的 stderr 被重新導向就會丟例外。
# 所以改為 Continue，並在關鍵步驟手動檢查 $LASTEXITCODE。
$ErrorActionPreference = "Continue"
$RepoDir = (Resolve-Path "$PSScriptRoot\..\..").Path

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "    ok  $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "    !!  $msg" -ForegroundColor Yellow }

function Set-UserEnv([string]$Name, [string]$Value) {
    $cur = [Environment]::GetEnvironmentVariable($Name, "User")
    if ($cur -ne $Value) {
        [Environment]::SetEnvironmentVariable($Name, $Value, "User")
        Ok "$Name = $Value (user scope)"
    } else { Ok "$Name already set" }
    Set-Item -Path "Env:$Name" -Value $Value
}

function Get-SacState {
    try { $s = (Get-MpComputerStatus -ErrorAction Stop).SmartAppControlState; if ($s) { return "$s" } } catch { }
    $v = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy" `
          -Name VerifiedAndReputablePolicyState -ErrorAction SilentlyContinue).VerifiedAndReputablePolicyState
    switch ($v) { 0 { return "Off" } 1 { return "On" } 2 { return "Eval" } default { return "Unknown" } }
}

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

function Winget-Ensure([string]$Id) {
    winget list --id $Id --exact --accept-source-agreements *> $null
    if ($LASTEXITCODE -eq 0) { Ok "$Id already installed"; return }
    winget install --id $Id --exact --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { Warn "winget install $Id returned $LASTEXITCODE" } else { Ok "$Id installed" }
}

# ─────────────────────────────────────────────────────────────────────
Step "0. Sanity checks"
if ($PSVersionTable.PSVersion.Major -lt 5) { throw "PowerShell 5.1+ required" }
if (-not (Test-Path ($Root.Substring(0, 2) + "\"))) {
    throw "Drive for -Root '$Root' does not exist. Pass e.g. -Root C:\proj"
}
Ok "PowerShell $($PSVersionTable.PSVersion); repo = $RepoDir"
if ($RepoDir -match "OneDrive") { Warn "Repo is inside OneDrive. Move it out (OneDrive locks .venv files)." }
$sac = Get-SacState
Ok "Smart App Control: $sac"
if ($PythonSource -eq "auto") { $PythonSource = if ($sac -in @("On", "Eval", "Unknown")) { "system" } else { "uv" } }
Ok "Python source: $PythonSource"

# ─────────────────────────────────────────────────────────────────────
if (-not $SkipWinget) {
    Step "1. Tools via winget"
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "winget not found. Install 'App Installer' from Microsoft Store, or use -SkipWinget."
    }
    Winget-Ensure "Git.Git"
    Winget-Ensure "astral-sh.uv"
    Winget-Ensure "Microsoft.VCRedist.2015+.x64"
    if ($PythonSource -eq "system") { Winget-Ensure "Python.Python.3.11" }   # python.org，PSF 簽章
    Refresh-Path
}

# ─────────────────────────────────────────────────────────────────────
Step "2. User environment variables (everything heavy lives under $Root)"
New-Item -ItemType Directory -Force -Path "$Root\cache\uv", "$Root\python", "$Root\data", "$Root\models" | Out-Null
Set-UserEnv "UV_CACHE_DIR"          "$Root\cache\uv"
Set-UserEnv "UV_PYTHON_INSTALL_DIR" "$Root\python"
Set-UserEnv "UV_LINK_MODE"          "copy"
Set-UserEnv "COACH_DATA_DIR"        "$Root\data"
Set-UserEnv "COACH_MODELS_DIR"      "$Root\models"
Set-UserEnv "PYTHONUTF8"            "1"
Set-UserEnv "OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS" "0"     # MSMF 相機開啟從十幾秒降到 1–2 秒
if ($PythonSource -eq "system") { Set-UserEnv "UV_PYTHON_PREFERENCE" "only-system" }
else { Set-UserEnv "UV_PYTHON_PREFERENCE" "managed" }

# ─────────────────────────────────────────────────────────────────────
Step "3. Git global settings"
if (Get-Command git -ErrorAction SilentlyContinue) {
    git config --global core.longpaths true
    git config --global core.autocrlf false
    git config --global init.defaultBranch main
    git config --global pull.rebase true
    git config --global fetch.prune true
    if (-not (git config --global user.name)) { Warn "git user.name not set:  git config --global user.name 'JoeyHuang329'" }
    if (-not (git config --global user.email)) { Warn "git user.email not set: git config --global user.email <GitHub noreply email>" }
    Ok "git configured"
} else { Warn "git not on PATH (open a new terminal after winget)" }

# ─────────────────────────────────────────────────────────────────────
Step "4. .venv from uv.lock"
Push-Location $RepoDir
try {
    $venvPy = Join-Path $RepoDir ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) {
        $base = & $venvPy -c "import sys; print(sys.base_prefix)" 2>$null
        $isManaged = "$base" -like "$Root\python*"
        if (($PythonSource -eq "system" -and $isManaged) -or ($PythonSource -eq "uv" -and -not $isManaged)) {
            Warn "existing .venv was built from a different Python ($base) -> recreating"
            Remove-Item -Recurse -Force (Join-Path $RepoDir ".venv")
        }
    }
    if ($PythonSource -eq "uv") { uv python install 3.11 }
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "uv not on PATH; open a new terminal and re-run" }
    uv sync --locked
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }
    Ok "venv ready: $RepoDir\.venv"

    $checks = @(
        @("ssl",       "import ssl; print(ssl.OPENSSL_VERSION)"),
        @("cv2",       "import cv2; print(cv2.__version__)"),
        @("mediapipe", "import mediapipe as m; print(m.__version__)"),
        @("sounddevice", "import sounddevice as s; print(s.__version__)")
    )
    foreach ($c in $checks) {
        $out = uv run python -c $c[1] 2>&1
        if ($LASTEXITCODE -eq 0) { Ok "$($c[0]): $($out | Select-Object -Last 1)" }
        else { Warn "$($c[0]) import FAILED: $($out | Select-Object -Last 1)"; Warn "run tools\setup\diagnose_windows.ps1 and send the output" }
    }

    $dup = uv pip list 2>$null | Select-String -Pattern "^opencv-python(-headless)?\s"
    if ($dup) { Warn "opencv-python is also installed -> run: uv remove opencv-python" }

    if (-not $SkipModels) {
        Step "5. MediaPipe models (+ SHA-256 lock)"
        uv run python tools/fetch_models.py
        if ($LASTEXITCODE -ne 0) { Warn "model download incomplete (see message above)" }
    }

    Step "6. Tests + environment report"
    uv run python -m pytest
    uv run python tools/env_report.py --no-camera
    uv run python -m coach --print-config | Select-Object -First 5
} finally {
    Pop-Location
}

Write-Host "`nAll done. Open a NEW terminal so the user environment variables are picked up." -ForegroundColor Green
Write-Host "Next: uv run python tools/camera_probe.py   (find a working camera)" -ForegroundColor Green
Write-Host "      uv run python tools/smoke_test.py     (T0.1)" -ForegroundColor Green
