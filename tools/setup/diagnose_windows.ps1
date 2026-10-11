<#
.SYNOPSIS
  Windows 環境診斷（W1 修正）：Smart App Control、Python ssl、相機裝置與權限。
  只讀取、不修改任何設定。輸出同時寫到 docs\devlog\env\diagnose_<主機>_<時間>.txt。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\tools\setup\diagnose_windows.ps1
#>
[CmdletBinding()]
param([switch]$NoCameraProbe)

$ErrorActionPreference = "Continue"
$RepoDir = (Resolve-Path "$PSScriptRoot\..\..").Path
$OutDir = Join-Path $RepoDir "docs\devlog\env"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$Out = Join-Path $OutDir ("diagnose_{0}_{1}.txt" -f $env:COMPUTERNAME, (Get-Date -Format "yyyyMMdd_HHmmss"))
$lines = New-Object System.Collections.Generic.List[string]
function Say([string]$s) { Write-Host $s; $lines.Add($s) }
function Section([string]$s) { Say ""; Say "=== $s ===" }

# ─────────────────────────────────────────────────────────────────────
Section "1. Windows / Smart App Control"
$os = Get-CimInstance Win32_OperatingSystem
Say ("OS: {0} build {1}" -f $os.Caption, $os.BuildNumber)
$sac = $null
try { $sac = (Get-MpComputerStatus -ErrorAction Stop).SmartAppControlState } catch { }
if (-not $sac) {
    # 0 = Off, 1 = On (enforce), 2 = Evaluation
    $v = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy" `
          -Name VerifiedAndReputablePolicyState -ErrorAction SilentlyContinue).VerifiedAndReputablePolicyState
    $sac = switch ($v) { 0 {"Off"} 1 {"On"} 2 {"Eval"} default {"Unknown"} }
}
Say "Smart App Control: $sac"
if ($sac -in @("On", "Eval")) {
    Say "  -> SAC may block unsigned binaries (uv-managed Python DLLs, .venv\Scripts\*.exe launchers)."
    Say "     Fix: use python.org Python (signed) + always 'uv run python -m ...'. See docs\setup\06."
}

# ─────────────────────────────────────────────────────────────────────
Section "2. Recently blocked files (Code Integrity log, last 24 h)"
try {
    $since = (Get-Date).AddHours(-24)
    $ev = Get-WinEvent -FilterHashtable @{ LogName = "Microsoft-Windows-CodeIntegrity/Operational";
                                           Id = 3033, 3034, 3076, 3077; StartTime = $since } `
                       -ErrorAction Stop -MaxEvents 200
    $files = $ev | ForEach-Object {
        if ($_.Message -match "attempted to load (.+?) that did not meet") { $Matches[1] }
        elseif ($_.Message -match "(\S+\.(dll|pyd|exe))") { $Matches[1] }
    } | Sort-Object -Unique
    if ($files) { $files | ForEach-Object { Say "  blocked: $_" } } else { Say "  (none)" }
} catch { Say "  (could not read log: $($_.Exception.Message))" }

# ─────────────────────────────────────────────────────────────────────
Section "3. Python inside .venv"
Push-Location $RepoDir
try {
    $py = Join-Path $RepoDir ".venv\Scripts\python.exe"
    if (Test-Path $py) {
        Say ("python: " + (& $py -c "import sys; print(sys.version.split()[0], sys.base_prefix)" 2>&1))
        Say ("ssl:    " + (& $py -c "import ssl; print(ssl.OPENSSL_VERSION)" 2>&1 | Select-Object -Last 1))
        Say ("cv2:    " + (& $py -c "import cv2; print(cv2.__version__)" 2>&1 | Select-Object -Last 1))
        Say ("mp:     " + (& $py -c "import mediapipe as m; print(m.__version__)" 2>&1 | Select-Object -Last 1))
        Say ("sd:     " + (& $py -c "import sounddevice as s; print(s.__version__)" 2>&1 | Select-Object -Last 1))
    } else { Say "  .venv not found (run bootstrap first)" }
    Say ("UV_PYTHON_PREFERENCE = " + [Environment]::GetEnvironmentVariable("UV_PYTHON_PREFERENCE", "User"))
} finally { Pop-Location }

# ─────────────────────────────────────────────────────────────────────
Section "4. Camera devices"
$cams = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
        Where-Object { $_.Class -in @("Camera", "Image") }
if ($cams) {
    foreach ($c in $cams) {
        $kind = if ($c.InstanceId -like "USB\*") { "USB (UVC)" } else { "built-in / MIPI (MSMF only)" }
        Say ("  {0} | status={1} | {2} | {3}" -f $c.FriendlyName, $c.Status, $kind, $c.InstanceId)
    }
} else { Say "  no Camera/Image class device found -> driver missing or camera disabled in BIOS/hotkey" }

Section "5. Camera privacy settings"
$base = "HKCU:\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
$g = (Get-ItemProperty $base -Name Value -ErrorAction SilentlyContinue).Value
$np = (Get-ItemProperty "$base\NonPackaged" -Name Value -ErrorAction SilentlyContinue).Value
Say "  camera access (global):       $g"
Say "  desktop apps (NonPackaged):   $np"
if ($g -eq "Deny" -or $np -eq "Deny") {
    Say "  -> Settings > Privacy & security > Camera: turn ON 'Let desktop apps access your camera'"
}

Section "6. Apps that commonly hold the camera"
$busy = Get-Process -ErrorAction SilentlyContinue |
        Where-Object { $_.ProcessName -match "^(Teams|ms-teams|LINE|Zoom|obs64|Discord|WindowsCamera|Skype)$" }
if ($busy) { $busy | ForEach-Object { Say "  running: $($_.ProcessName)" } } else { Say "  (none)" }

# ─────────────────────────────────────────────────────────────────────
if (-not $NoCameraProbe -and (Test-Path (Join-Path $RepoDir ".venv\Scripts\python.exe"))) {
    Section "7. OpenCV camera probe (index 0-3 x MSMF/DSHOW)"
    Push-Location $RepoDir
    try {
        $probe = & uv run python tools/camera_probe.py --max-index 4 --no-window 2>&1
        $probe | ForEach-Object { Say "  $_" }
    } finally { Pop-Location }
}

$lines | Set-Content -Encoding UTF8 $Out
Write-Host "`n[saved] $Out" -ForegroundColor Green
Write-Host "Please send this file back (docs\devlog\env\)." -ForegroundColor Green
