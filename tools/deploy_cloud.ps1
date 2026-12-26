# 部署到 Cloud Run（v4 DP1；docs/v4/E15 §4.5、§5）。只能由使用者自己執行：會用您的 Google 帳號，而且會收費。
#     pwsh tools/deploy_cloud.ps1 -Project <專案 ID> -ClientId <xxx.apps.googleusercontent.com>
#     pwsh tools/deploy_cloud.ps1 -Project <專案 ID> -Show      # 只印出指令，什麼都不做
#     pwsh tools/deploy_cloud.ps1 -Project <專案 ID> -Stop      # 沒有人用時不留機器（Demo 後馬上做）
#     pwsh tools/deploy_cloud.ps1 -Project <專案 ID> -Delete    # 刪掉服務；使用者資料的 bucket 會留著
param(
    [Parameter(Mandatory)][ValidatePattern("^[a-z][a-z0-9-]{4,28}[a-z0-9]$")][string]$Project,
    [ValidatePattern("^([A-Za-z0-9_-]+\.apps\.googleusercontent\.com)?$")][string]$ClientId = "",
    [string]$Service = "spp-coach",
    [string]$Region = "asia-east1",
    [string]$Bucket = "$Project-coach-data",
    [switch]$NoData,
    [switch]$Show,
    [switch]$Stop,
    [switch]$Delete
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot
$where = @("--project", $Project, "--region", $Region)

function Confirm-Run([string]$What, [object[]]$Commands) {
    Write-Host "`n$What"
    foreach ($c in $Commands) { Write-Host "  gcloud $($c -join ' ')" }
    if ($Show) { Write-Host "`n[deploy] -Show：什麼都沒有執行。"; exit 0 }
    if ((Read-Host "`n輸入 yes 才會執行") -cne "yes") { Write-Host "[deploy] 已取消。"; exit 1 }
    foreach ($c in $Commands) {
        & gcloud @c
        if ($LASTEXITCODE -ne 0) { Write-Host "[deploy] 上面的指令失敗，已停止。"; exit 1 }
    }
}

if (-not $Show) {
    if (-not (Get-Command gcloud -ErrorAction SilentlyContinue)) {
        Write-Host "[deploy] 找不到 gcloud。請先安裝，再重新開一個 PowerShell：winget install Google.CloudSDK"
        exit 1
    }
    if (-not (& gcloud auth list --filter=status:ACTIVE "--format=value(account)")) {
        Write-Host "[deploy] 還沒有登入。請執行：gcloud auth login"
        exit 1
    }
}
if ($Stop) {
    Confirm-Run "沒有人用時不留機器（下一位使用者要多等幾秒）：" @(, (@("run", "services", "update", $Service, "--min-instances", "0") + $where))
    exit 0
}
if ($Delete) {
    Confirm-Run "刪除服務 $Service（網址會消失）：" @(, (@("run", "services", "delete", $Service) + $where))
    Write-Host "[deploy] 使用者資料還在 gs://$Bucket 。確定不要了，再自己到 Console 刪除這個 bucket。"
    exit 0
}

# 模型與語音檔不在 Git 裡，少了它們雲端版不能用
$missing = @("models/pose_landmarker_full.task", "models/pose_landmarker_lite.task", "data/cache/audio/zh_TW/manifest.json", "data/cache/audio/en/manifest.json") |
    Where-Object { -not (Test-Path (Join-Path $root $_)) }
if ($missing) {
    Write-Host "[deploy] 缺少檔案：$($missing -join '、')"
    Write-Host "         模型：uv run python tools/fetch_models.py"
    Write-Host "         語音：uv sync --locked --group tts; uv run python -m coach.build cues"
    if (-not $Show) { exit 1 }
}

$commands = @()
$commands += , @("services", "enable", "run.googleapis.com", "cloudbuild.googleapis.com", "artifactregistry.googleapis.com", "storage.googleapis.com", "--project", $Project)
$deploy = @("run", "deploy", $Service, "--source", $root, "--allow-unauthenticated", "--execution-environment", "gen2",
    "--min-instances", "1", "--max-instances", "1", "--timeout", "3600", "--concurrency", "80", "--cpu", "2", "--memory", "2Gi", "--no-cpu-throttling")
if ($ClientId) { $deploy += @("--set-env-vars", "COACH_GOOGLE_CLIENT_ID=$ClientId") }
if ($NoData) {
    Write-Host "[deploy] -NoData：重新部署或重新啟動後，所有人的紀錄都會消失。"
} else {
    $exists = $false
    if (-not $Show) {
        $ErrorActionPreference = "Continue"
        & gcloud storage buckets describe "gs://$Bucket" --project $Project "--format=value(name)" 2>$null | Out-Null
        $exists = $LASTEXITCODE -eq 0
        $ErrorActionPreference = "Stop"
    }
    if (-not $exists) {
        $commands += , @("storage", "buckets", "create", "gs://$Bucket", "--project", $Project, "--location", $Region,
            "--uniform-bucket-level-access", "--public-access-prevention")
    }
    # 映像裡的程式用 uid 10001 執行（見 Dockerfile）；不指定的話掛載的資料夾屬於 root，寫不進去
    $deploy += @("--add-volume", "mount-path=/data,type=cloud-storage,bucket=$Bucket,mount-options=uid=10001;gid=10001")
}
$commands += , ($deploy + $where)

Write-Host "會收費的項目：Cloud Run（--min-instances 1：沒有人用也會持續計費）、Cloud Build、Artifact Registry、Cloud Storage。"
Write-Host "請先在 Console 設好預算提醒。Demo 結束後馬上執行 -Stop。"
Confirm-Run "將執行：" $commands
Write-Host "`n[deploy] 完成。接著："
Write-Host "  1. 把上面的 https 網址加到 Google 用戶端的 Authorized JavaScript origins。"
Write-Host "  2. 用手機行動網路測：開啟網址 → 做 3 下深蹲 → 有聲音 → 重新部署後歷史還在。"
