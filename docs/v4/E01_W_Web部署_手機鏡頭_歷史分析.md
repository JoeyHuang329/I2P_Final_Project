# E01 · W：Web 部署（手機鏡頭）＋歷史分析＋AI 週報

> 任務：W1（spike）、W2、W3、W4。依據：11/24 的 `v2plan/02_部署形態…md` §2–§4，依 V3 現況簡化成「兩天、現場區網」版本。

---

## 1. 目標

1. **任何人用手機打開一個網址（掃 QR）就能當鏡頭**：手機跑 MediaPipe，只傳骨架；筆電上的 Python 引擎照舊計數、說話、錄檔。
2. 歷史分析（insights、結算、週報）在手機上也能看。
3. 筆電鏡頭模式完全不受影響（R6 拔網路、評審抽考都用它）。

**不做**：雲端部署、帳號登入、多人同時各自一組（EngineService 一次只跑一組——Demo 時夠用）。

## 2. 架構

```
iPhone Safari / Android Chrome                         筆電（uv run python -m coach.web；預設 127.0.0.1:8765）
┌──────────────────────────────────────┐               ┌─────────────────────────────────────────────┐
│ /cam 頁                               │  wss://…/ws/cam│ RemoteSource（asyncio queue → 迭代器）         │
│ getUserMedia → tasks-vision (VIDEO)   │ ─────────────► │ RawFrame(bgr=None, pose=PoseFrame, luma)     │
│ 33 點 kp2d+vis、world kp3d、          │  每幀 JSON     │ RemotePoseBackend.infer() → 直接回傳 pose     │
│ ROI 平均亮度、image_wh、ts             │                │ Tier1Pipeline → SetSession（完全不變）         │
│ canvas 畫自己的骨架＋計數（SSE）       │ ◄───────────── │ SSE（既有 /events）＋語音由筆電喇叭播放（D11）   │
└──────────────────────────────────────┘                └─────────────────────────────────────────────┘
```

**為什麼語音留在筆電**：既有音訊路徑（WASAPI、預合成、延遲已量）不動；Demo 時筆電接喇叭。手機播放是 Future Work。

## 3. 要改的程式（已對照 V3 程式碼）

| 檔案 | 改動 |
|---|---|
| `pyproject.toml`／`uv.lock` | 加 `websockets`（uvicorn 的 WebSocket 需要；目前 lock 裡**沒有** websockets／wsproto）→ `uv lock` |
| `source/base.py` | `RawFrame.bgr` 可為 None；新增 `pose: PoseFrame | None`、`luma: float | None`；`size` 在沒有影像時用 `pose.image_wh` |
| `source/remote.py`（新） | `RemoteSource`：thread-safe queue；`push(payload)`；迭代器 `__iter__` 依時間戳產生 RawFrame；超過 `max_gap` 沒資料 → 結束迭代（交給 EngineService 既有重試） |
| `perception/tier1/remote_backend.py`（新） | `RemotePoseBackend.infer(raw) → raw.pose`；`declares()` 同 MediaPipe；仍經過 `SubjectLock`？→ **不經過**（手機端 `numPoses=1`，鎖定交給手機只送一個人） |
| `engine/setup_check.py::_lighting` | `raw.bgr is None` 時用 `raw.luma` |
| `app/overlay.py` | 沒有影像時用深色底畫骨架（筆電畫面仍可看） |
| `app/engine_service.py` | `_source_cli` 支援 `source.kind=remote`；`remote_source` 屬性給 WebSocket 端點推資料 |
| `web/remote_routes.py`（新） | `GET /cam`（手機頁）、`WS /ws/cam`（收骨架、回 ping/pong）、`GET /api/qr`（產生 QR 的 SVG：純 Python 小函式或 `segno`——**優先不加依賴**，用內建 QR 編碼器較麻煩 → 可接受加 `segno`（純 Python、無相依）） |
| `web/templates/cam.html`＋`static/cam.js`（新，約 300 行） | 開鏡頭（後鏡頭／前鏡頭切換）、tasks-vision `PoseLandmarker`（`runningMode: "VIDEO"`、`numPoses: 1`、GPU delegate 失敗退 CPU）、每幀送 JSON、canvas 畫骨架、訂閱 SSE 顯示計數與解說卡（C1） |
| `web/static/vendor/mediapipe/`（新） | 從 npm 取 `@mediapipe/tasks-vision` 的 `vision_bundle.mjs` 與 `wasm/*`；模型用既有 `models/pose_landmarker_full.task`（由 `/models/…` 路由提供）。**離線可用、不靠 CDN** |
| `.gitattributes` | `src/coach/web/static/vendor/** linguist-vendored`（保護 D18） |
| `tools/tunnel.ps1`（新，UTF-8 BOM） | 啟動 `cloudflared tunnel --url http://localhost:8765`，抓出 `*.trycloudflare.com` 網址，寫到 `data/tunnel_url.txt`，首頁 QR 讀這個檔 |
| `docs/setup/08_phone_camera.md`（新） | 三種連線方式的步驟（§5） |
| `web/app.py` 的 cross-site 中介層（V3） | ⚠ **經 Tunnel 時會誤擋**：Tunnel 在 Cloudflare 端終止 TLS，伺服器看到的 `request.url.scheme` 是 `http`，但手機送來的 `Origin` 是 `https://…trycloudflare.com` → 所有 POST（開始、停止、AI 分析）會被 403。修法：比對時採用 `X-Forwarded-Proto`／`X-Forwarded-Host`（只在 `web.trust_proxy: true` 時），或比對 host 不比對 scheme；WebSocket 端點也要檢查 Origin 屬於同一 host |

協定（JSON，先求能除錯）：
```jsonc
// 手機 → 筆電
{"t":"hello","w":1280,"h":720,"facing":"environment"}
{"t":"lm","ts":12345.6,"k":[[x,y,v],…33],"w3":[[x,y,z],…33],"luma":118}
{"t":"ping","c0":12345.6}
// 筆電 → 手機
{"t":"pong","c0":…,"s":…}
```
時間：筆電收到時用 `time.perf_counter()` 重新打時間戳（單鏡頭不需要時鐘同步；雙鏡頭才需要，見 v2plan/01）。

## 4. 手機端注意事項

- **HTTPS 才能開鏡頭**（`localhost` 例外）——所以手機一定要走 Tunnel 或自簽憑證。
- iOS Safari：要使用者手勢（按「開始」）才能 `play()` 影片；鎖定螢幕方向建議橫向；後鏡頭 `facingMode: "environment"`。
- 效能：先用 `pose_landmarker_full`；手機 fps < 15 時自動改 `lite`（`/models/pose_landmarker_lite.task`，lock 裡已有）。
- 每 5 秒在手機畫面角落顯示 fps 與往返延遲，Demo 時可以講。
- 斷線：WebSocket 斷了就每秒重連；筆電端 `RemoteSource` 超過 2 秒沒資料 → EngineService 顯示「鏡頭重試中」（沿用既有 UI）。

## 5. 三種連線方式

| 方式 | 何時用 | 步驟 |
|---|---|---|
| **Cloudflare Quick Tunnel**（預設；伺服器維持只聽本機即可） | 現場有網路 | `winget install Cloudflare.cloudflared`（一次）→ `pwsh tools/tunnel.ps1` → 首頁 QR |
| **筆電熱點＋自簽憑證** | 現場沒網路 | Windows 行動熱點 → `uv run python -m coach.web --set web.host=0.0.0.0 --ssl`（`web.host` 預設只聽本機 127.0.0.1；`--ssl` 是新增旗標：用 `cryptography` 或 `trustme` 產生自簽憑證——**會加依賴**；或預先用 `mkcert` 產生放 `data/certs/`）→ iPhone 首次要「繼續前往」並信任 |
| **只用筆電鏡頭** | 前兩者都失敗 | = V3 現況 |

> Tunnel 的延遲會比區網高（流量繞 Cloudflare），安全提醒 ≤ 200 ms 在手機模式下不保證；報告與 Demo 都說「精準模式用筆電鏡頭」。

## 6. W3／W4：歷史分析上網

- **W3**：`insights.html`、`summary.html`、`planner.html` 加 `@media (max-width: 600px)` 版面；canvas 依寬度縮放。
- **W4 AI 週報**：`recording/weekly.py` 彙總最近 7 天（每家族組數、有效率、最常見無效原因、進步曲線的斜率、加碼結果）→ 規則版 3 句（模板，雙語）→ 有 Gemma 時改寫（同 V3 的驗證器：schema、句尾、禁用詞、**輸出語言跟著 UI**）。放在 insights 頁頂端。

## 7. 備案（W1 失敗時）

W1 spike 失敗（iOS 不相容、效能太差）→ 不再投入，改為：
- 手機只當「遙控器與第二螢幕」：手機打開 `/live`（同一個 SSE），看計數、解說、精華重播；鏡頭仍是筆電。
- 這樣「掃 QR 就能參與」的體驗保留，風險幾乎為零（只需要 W3 的響應式版面＋Tunnel）。

## 8. 測試

| 測試 | 內容 |
|---|---|
| `test_remote_source.py` | 推入一段錄好的骨架（從 golden 轉成協定 JSON）→ 計數與直接重播完全相同（**最重要的回歸測試**） |
| `test_remote_routes.py` | TestClient WebSocket：hello、lm、ping；壞資料不讓伺服器掛；斷線後 Session 正常結束 |
| 實機（U） | iPhone：開鏡頭、3 下深蹲、斷網 5 秒恢復、關頁 → 筆電顯示重試 |

## 9. 給 Claude Code 的開工指令（可直接貼）

```
讀 CLAUDE.md 與 E01。先做 W1 spike：最小可行的 /cam 頁 + WS /ws/cam + RemoteSource + RemotePoseBackend，
讓手機經 Cloudflare Quick Tunnel 送骨架、筆電計數。tasks-vision 從 npm 取並 vendor 到 static/vendor/mediapipe，
不要用 CDN。加 websockets 依賴並 uv lock。寫 test_remote_source.py：golden 錄檔經協定重播，計數必須與直接重播相同。
完成後跑全套 pytest 與 ruff，commit 並 tag v4-cp1，然後告訴我怎麼在 iPhone 上測。
```
