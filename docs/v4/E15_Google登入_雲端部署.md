# E15 · Google 登入與雲端部署

> 任務：AU1（Google 登入）、DP1（雲端模式與部署）。依賴 E14 的 HUB1、PA1。
> 分工：**程式由 Claude Code 先寫好並用假資料測過；帳號、專案、付款與實際部署只能由使用者做**（§3、§5），不能放進夜間任務。
> 標 🔎 的是 2026-12-26 查過官方文件的；其他是設計決定。

---

## 1. 三種使用方式並存

| | 筆電本機（現在） | 筆電＋Tunnel | 雲端 |
|---|---|---|---|
| 鏡頭 | 筆電或手機 | 手機 | **任何裝置的瀏覽器**（都走 `/cam`） |
| 登入 | 本機選玩家 | 房間碼 | Google 或訪客 |
| 語音 | 筆電喇叭 | 手機 | 手機／瀏覽器（PA1） |
| 本機 AI（Gemma） | 有 | 有 | **沒有**，用規則版 |
| 影像錄檔 | 有 | 沒有 | **沒有**，只有骨架 |
| 沒有網路 | 可用 | 不行 | 不行 |

**Demo 的主線仍然是筆電本機**，雲端是加分展示。會場網路壞掉時，主線不能受影響。

## 2. AU1：Google 登入

### 2.1 流程

用 Google Identity Services 的登入按鈕，瀏覽器拿到 ID token 後送到我們的後端驗證。**不需要 client secret**，client ID 本來就是公開資訊。

```
[使用 Google 登入] → credential(ID token) → POST /auth/google
  → 後端驗證 → 建立或找到玩家 → 設 session cookie
```

### 2.2 後端

1. 依賴加 `google-auth`（要 `uv lock` 並告知使用者）。
2. 用 `google.oauth2.id_token.verify_oauth2_token(token, request, client_id)`；檢查 `iss` 與 `aud`。
3. CSRF：`g_csrf_token` 的 cookie 與表單值必須相同。🔎
4. **用 `sub` 當唯一識別**，不要用 email（email 會換）。只存 `sub`、顯示名稱；**不存 email 與大頭照網址**。
5. 自己的 session：隨機 32 bytes，伺服器端存雜湊；cookie 設 `HttpOnly`、`SameSite=Lax`，https 時加 `Secure`；7 天到期；有登出。
6. 第一次登入：問要不要把目前本機玩家的紀錄接過來。預設否。
7. 設定：`auth.google_client_id`（或環境變數 `COACH_GOOGLE_CLIENT_ID`）。**沒設定就不顯示按鈕**，其他功能照常。
8. 開關 `features.google_login`，預設關。

### 2.3 頁面

- 只有登入頁載入 `https://accounts.google.com/gsi/client`。CSP 要放行 GSI 的 script、frame、connect 與 style。🔎
- 🔎 本機測試要用 `http://localhost:8765`，**不是** `127.0.0.1`；`Referrer-Policy` 要設 `no-referrer-when-downgrade`。登入頁若用 127.0.0.1 開啟，就提供改用 localhost 的連結。
- 在 LINE、Instagram 等 App 內建瀏覽器，Google 登入可能被擋，偵測到就提示「請用 Safari 或 Chrome 開啟」。
- 沒有網路時按鈕載入失敗 → 顯示「以訪客繼續」。

### 2.4 Tunnel 不支援 Google 登入

Google 要求事先登記網址，而 Quick Tunnel 每次的網址都不同。所以 Tunnel 模式只用房間碼與訪客，**不要顯示 Google 按鈕**。固定網址要靠雲端版。

### 2.5 測試（不連 Google）

用假的驗證函式：正常、過期、`aud` 錯、`iss` 錯、CSRF 不符、同一 `sub` 再登入、登出後舊 cookie 失效、未登入看別人的歷史 → 403。

## 3. 使用者要做：建立 Google 用戶端（約 15 分鐘，白天做）

1. 到 Google Cloud Console 建立專案，例如 `spp-coach`。
2. **Google Auth Platform → Branding**：填 App 名稱與您的 email。
3. **Audience**：選 External，維持 Testing，把您和組員的 Gmail 加入 test users。
4. **Clients → Create client → Web application**，在 Authorized JavaScript origins 加：
   - `http://localhost`
   - `http://localhost:8765`
   - 雲端網址（§5 部署後再補）
5. 複製 client ID（結尾是 `.apps.googleusercontent.com`）。它不是秘密，可以貼給 Claude Code；**畫面上若有 client secret，不要貼給任何人，也用不到**。
6. 在筆電上測：
   ```powershell
   $env:COACH_GOOGLE_CLIENT_ID = "您的 client ID"
   uv run python -m coach.web --profile preview --set features.google_login=true
   ```
   用 `http://localhost:8765` 開啟。

> 🔎 Testing 狀態一般限制 100 位名單內的測試者。官方有一頁說只要求姓名、email 這類基本資料時，名單外的人也能登入，另一頁的表格則沒有寫這個例外。**保險做法：把會示範的帳號都加進名單**，評審用訪客模式。

## 4. DP1：雲端模式

### 4.1 選 Cloud Run

| 選項 | 判斷 |
|---|---|
| **Cloud Run**（採用） | 固定的 https 網址，Google 登入與手機鏡頭都需要；支援 WebSocket；有台灣機房 `asia-east1` 🔎 |
| 虛擬機＋自己裝 | 檔案保存比較單純，但要自己處理網域與憑證 |
| Vercel 之類的無伺服器平台 | 不適合。引擎需要長時間連線與常駐狀態 |

🔎 必須接受的限制：

- WebSocket 連線最長 60 分鐘（預設 5 分鐘），要設 `--timeout 3600`，手機端要能重連（W1 已會）。
- 多個實例之間不共享記憶體，黏著連線只是盡力而為。我們的狀態都在記憶體裡，所以**最多一個實例**。
- 實例上限偶爾會短暫超過，所以房間資料也要存檔，找不到房間時顯示清楚的訊息。

### 4.2 `config/profiles/cloud.yaml` 與程式差異

- 監聽 `0.0.0.0:$PORT`；`access.py` 增加「雲端」身分：**不把任何請求當成本機管理者**。
- 來源只允許 `remote`；關閉 `camera`、`synthetic`、`replay` 上傳、`/api/skip-setup`、AI 安裝、校準。
- 同時最多 4 組；滿了顯示「目前人數已滿，請稍後」。
- 基本防濫用：登入、建房、開始都有每分鐘次數限制；訊息大小沿用 W1 的上限。
- 首次使用顯示告知：收集骨架座標與次數、不傳影像、用途、怎麼刪除；同意後才開始。設定頁有「刪除我的資料」。
- 訪客資料 24 小時後刪除。
- `/api/alive` 給平台檢查，不含任何使用者資料。（原本寫 `/healthz`；Cloud Run 官方文件建議避開 `z` 結尾的路徑，12/26 查證。）

> **N11 實作後的差異**（12/26）：雲端版**沒有房間、檢討影片、跳過架機檢查**。房間的設計是「有人坐在主機前面控制」，搬到雲端要重做權限，今晚不做。登入頁就是「告知＋同意」頁；「刪除我的資料」在右上角的「帳號與我的資料」。

### 4.3 資料保存

容器裡的檔案在重啟後會消失。做法：把 Cloud Storage bucket 掛成 `COACH_DATA_DIR`，程式幾乎不用改。

- 我們只有小型 JSON、JSONL 與 npz，沒有資料庫，單一實例寫入，風險可接受。
- **還沒實際驗證過**：部署後要測「做一組 → 重新部署 → 歷史與等級還在」。不行的話就標明「雲端為展示版，資料不保留」，不要假裝有保存。

### 4.4 打包：`Dockerfile`

> 您的限制是不用 Docker。**這裡不需要在筆電安裝 Docker**：`Dockerfile` 只是一份打包說明，由 Google 的 Cloud Build 在雲端執行。🔎

- `python:3.11-slim`；裝 `libgl1`、`libglib2.0-0`（OpenCV 需要）、`libportaudio2`；用 `uv sync --locked --no-dev`；不裝 Ollama。
- 用非 root 使用者執行。
- **`.gcloudignore` 一定要自己寫**：沒有它時會參考 `.gitignore`，而模型檔、語音檔都被 Git 忽略，部署上去就會少檔案。要明確**包含** `models/*.task` 與語音快取，**排除** `data/sessions`、`reviews`、`players`、`.env`、`docs/temp.txt`、測試。
- 語音檔放進映像的唯讀路徑，不要放在 bucket。

### 4.5 `tools/deploy_cloud.ps1`

UTF-8 with BOM、PowerShell 7。先檢查 gcloud、登入狀態、專案、模型與語音檔是否齊全，**印出將執行的指令與會收費的項目，要使用者輸入 `yes` 才部署**。參數重點：

```
gcloud run deploy spp-coach --source . --region asia-east1 --allow-unauthenticated
  --min-instances 1 --max-instances 1 --timeout 3600 --concurrency 80 --cpu 2 --memory 2Gi --no-cpu-throttling
```

另附 `-Stop`（`--min-instances 0`）與 `-Delete`。

## 5. 使用者要做：部署（約 30 分鐘，白天做）

1. 安裝：`winget install Google.CloudSDK`，重開 PowerShell，`gcloud init` 選剛才的專案。
2. 在 Console 啟用帳單，並**先設預算提醒**。
3. 執行 `pwsh tools/deploy_cloud.ps1`，看完清單再輸入 `yes`。
4. 把網址加回 Google 用戶端的 Authorized JavaScript origins。
5. 用手機行動網路（不是同一個 Wi-Fi）測：登入 → 做 3 下深蹲 → 有聲音 → 重新部署後歷史還在。

**費用**：`--min-instances 1` 代表**沒有人用也會持續計費**。Demo 後立刻執行 `-Stop`，不需要了就 `-Delete`。實際金額請用 Google 的 pricing calculator 估，我沒有查到能直接套用的數字。

## 6. 誠實的限制

- 雲端版的安全提示要經過網路來回，**不能宣稱 200 毫秒內**。
- 只有單一實例，重新部署時進行中的訓練會中斷。
- 正式對外之前，個資告知與保存期限要請懂法規的人確認。
