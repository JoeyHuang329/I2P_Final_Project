# 開 Cloudflare Quick Tunnel，讓手機連到這台筆電的教練（v4 W2；docs/setup/08_phone_camera.md）
#     pwsh tools/tunnel.ps1                 # 伺服器在 8765
#     pwsh tools/tunnel.ps1 -Port 8799
# 先啟動伺服器：uv run python -m coach.web --set features.phone_camera=true features.phone_qr=true
# 這個視窗要一直開著；按 Ctrl+C 關閉 Tunnel。通行碼（token）只在首頁的 QR code 裡，這裡看不到。
param(
    [int]$Port = 8765,
    [string]$Cloudflared = ""
)
$ErrorActionPreference = "Stop"
$api = "http://127.0.0.1:$Port/api/phone"

if (-not $Cloudflared) {
    $found = Get-Command cloudflared -ErrorAction SilentlyContinue
    $places = @($(if ($found) { $found.Source }),
                "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe",
                "$env:ProgramFiles\cloudflared\cloudflared.exe")
    $Cloudflared = $places | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}
if (-not $Cloudflared) {
    Write-Host "[tunnel] 找不到 cloudflared。請先安裝，再重新開一個 PowerShell："
    Write-Host "         winget install Cloudflare.cloudflared"
    exit 1
}
try {
    Invoke-RestMethod -Uri $api -TimeoutSec 5 | Out-Null
} catch {
    Write-Host "[tunnel] 連不到 $api 。請先在另一個視窗啟動伺服器："
    Write-Host "         uv run python -m coach.web --set features.phone_camera=true features.phone_qr=true"
    exit 1
}
if (Test-Path "$HOME\.cloudflared\config.yml") {
    Write-Warning "有 $HOME\.cloudflared\config.yml 時 Quick Tunnel 可能開不起來；失敗的話先把它改名。"
}

$known = $false
Write-Host "[tunnel] 正在開 Tunnel（約 5–15 秒）…"
$ErrorActionPreference = "Continue"          # cloudflared 的一般訊息也寫在 stderr
try {
    & $Cloudflared tunnel --no-autoupdate --loglevel info --url "http://127.0.0.1:$Port" 2>&1 | ForEach-Object {
        $line = "$_"
        if (-not $known -and $line -match "https://[a-z0-9-]+\.trycloudflare\.com" -and $Matches[0] -ne "https://api.trycloudflare.com") {
            $url = $Matches[0]
            $body = @{ url = $url } | ConvertTo-Json -Compress
            Invoke-RestMethod -Uri $api -Method Post -Body $body -ContentType "application/json" -TimeoutSec 5 | Out-Null
            $known = $true
            Write-Host "[tunnel] 好了：$url"
            Write-Host "[tunnel] 打開 http://127.0.0.1:$Port/ ，用手機掃首頁的 QR code。這個視窗不要關。"
        } elseif ($line -match "\b(ERR|FTL)\b|failed") {
            Write-Host $line
        }
    }
} finally {
    if ($known) {
        try { Invoke-RestMethod -Uri $api -Method Delete -TimeoutSec 5 | Out-Null } catch { }
    }
}
if (-not $known) {
    Write-Host "[tunnel] 沒有拿到網址。請確認網路；仍然不行時改用筆電鏡頭。"
    exit 1
}
Write-Host "[tunnel] Tunnel 已關閉。"
