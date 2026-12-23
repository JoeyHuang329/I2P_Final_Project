# E01 · W：Web 部署（手機鏡頭）＋歷史分析＋AI 週報

> 任務：W1（spike）、W2、W3、W4。**2026-12-24 依 W1 實作結果改寫 §2–§4、§7–§9。**依據：11/24 的 `v2plan/02_部署形態…md` §2–§4，依 V3 現況簡化成「兩天、現場區網」版本。

---

## 1. 目標

1. **任何人用手機打開一個網址（掃 QR）就能當鏡頭**：手機跑 MediaPipe，只傳骨架；筆電上的 Python 引擎照舊計數、說話、錄檔。
2. 歷史分析（insights、結算、週報）在手機上也能看。
3. 筆電鏡頭模式完全不受影響（R6 拔網路、評審抽考都用它）。

**不做**：雲端部署、帳號登入、多人同時各自一組（EngineService 一次只跑一組——Demo 時夠用）。

## 2. 架構

```
iPhone Safari / Android Chrome                          筆電（uv run python -m coach.web；只聽 127.0.0.1:8765）
┌──────────────────────────────────────┐               ┌──────────────────────────────────────────────┐
│ /cam 頁                               │  wss://…/ws/cam│ RemoteChannel（佇列，屬於 EngineService）       │
│ getUserMedia → tasks-vision (VIDEO)   │ ─────────────► │   ts = 手機擷取時間 + 固定偏移                  │
│ 33 點 kp2d+vis、world kp3d、          │  每幀 JSON     │ RemoteSource → RawFrame(bgr=None, pose, luma)  │
│ 人體範圍亮度、擷取時間                 │                │ RemotePoseBackend → Tier1Pipeline → SetSession │
│ canvas 畫骨架＋計數＋提示              │ ◄───────────── │ 同一條 /ws/cam 送回計數、相位、提示             │
└──────────────────────────────────────┘               │ 筆電畫面照舊用 SSE；語音由筆電喇叭播放（D11）    │
                                                        └──────────────────────────────────────────────┘
```

**為什麼回傳也走 WebSocket**：Cloudflare Quick Tunnel 不支援 SSE。`/cam` 不使用 EventSource；筆電自己的 `/live` 是本機連線，仍用 SSE。

**為什麼時間戳用手機擷取時間**：偏移只在每次 `hello` 後的第一幀決定（`perf_counter − 手機時間`），之後不變；重連後保證遞增。用到達時間的話，網路卡 0.6 秒時積著的幀會同時到達，動作時間軸被壓扁——模擬「隨機延遲＋1% 的 0.6 秒卡頓」就會數錯（`test_arrival_time_would_miscount`）。

**為什麼語音留在筆電**：既有音訊路徑（WASAPI、預合成、延遲已量）不動；Demo 時筆電接喇叭。手機播放是 Future Work。

## 3. 程式（W1 已完成的部分；W2 另標）

| 檔案 | 內容 |
|---|---|
| `pyproject.toml`／`uv.lock` | 加 `websockets`（uvicorn 的 WebSocket 需要） |
| `source/base.py` | `RawFrame.bgr` 可為 None；新增 `pose`、`luma`；沒有影像時 `size` 用 `pose.image_wh` |
| `source/remote.py` | `parse_landmarks`（驗證協定）、`RemoteChannel`（佇列＋時鐘）、`RemoteSource`（超過 `stall_s` 沒資料就結束迭代）。時間戳跳超過 `gap_s` 時補一張「沒看到人」，做到一半的那一下記 `LOST_TRACKING` |
| `perception/tier1/remote_backend.py` | 原封不動交出手機的姿態；不經過 `SubjectLock`（手機 `numPoses: 1`） |
| `core/config.py`、`config/defaults.yaml` | `source.kind` 加 `remote`；`source.remote.*`：解析度、`stall_s`、`gap_s`、`queue_size`、`lite_below_fps` |
| `app/engine_service.py` | `RemoteChannel` 放在 service，重連時沿用，計數保留；`_frames` 對 `camera` 與 `remote` 都重試；remote 固定 `recording.save_video=false`、`num_poses=1`；不載入筆電的站立校準 |
| `setup_check.py::_lighting`、`app/overlay.py`、`_draw`（含 skeleton 模式）、`recorder.add` | 處理 `bgr=None`：用手機量的亮度、深色底、不寫影像（`video_idx=-1`）。手機中途轉向時，錄檔換算成同一個尺寸 |
| `web/access.py` | **誰可以打開哪一頁**：非本機 Host 只開放 `/cam`、`/ws/cam`（都要 token）與逐檔列出的靜態檔、模型；其餘 403，W3 再逐頁開放。帶有代理標頭（`Cf-Ray`…）的請求一律不算本機。Origin 在本機比對協定＋主機，在 Tunnel 只比對主機（TLS 在 Cloudflare 端終止） |
| `web/remote_routes.py` | `GET /cam`、`WS /ws/cam`、`GET /models/…`。WebSocket 自己檢查 Host、token、Origin（http middleware 管不到）；新手機的 hello 會接手，舊連線以 4409 關閉 |
| `web/app.py` | `.js`／`.mjs`／`.wasm` 的 Content-Type 寫死在程式裡，不受 Windows 登錄檔影響 |
| `web/templates/cam.html`＋`static/cam.js`、`cam.css` | 手機頁 |
| `web/static/vendor/mediapipe/` | `@mediapipe/tasks-vision` 1.5.0，只放用到的檔案（`vision_bundle.mjs`、`vision_wasm_internal.js/.wasm`）與授權檔，共約 15 MB；`VENDOR.json` 記錄來源與雜湊，測試會核對 |
| `web/routes.py`、`variation.html` | `/api/start` 接受 `source=remote`（旗標打開時）；卡片頁多一個「用手機鏡頭開始」 |
| W2：`GET /api/qr`、首頁 QR、`tools/tunnel.ps1`、`docs/setup/08_phone_camera.md` | W1 的 token 先印在終端機，W2 放進 QR |

⚠ **MediaPipe 的 JS 會把使用統計傳到 `odml.pa.googleapis.com`**（1.5.0 的 README 有寫，不含影像）。`/cam` 用 CSP `connect-src` 只允許連回筆電，把它擋掉。

協定（JSON）：
```jsonc
// 手機 → 筆電
{"t":"hello","w":1280,"h":720}                 // 每次連線、每次轉向或換鏡頭
{"t":"lm","ts":12345.6,"k":[[x,y,v],…33],"w3":[[x,y,z],…33],"luma":118}   // ts 是手機時鐘（毫秒）；沒看到人時 k=null
{"t":"ping","c0":12345.6}
// 筆電 → 手機
{"t":"pong","c0":12345.6}
{"t":"ev","e":{"type":"tick","valid":3,"attempted":4,…}}   // 同 /events，去掉本機路徑與錯誤細節
```
C1 的解說卡要送到手機時，把事件類型加進 `remote_routes.EVENT_TYPES`。

## 4. 手機端注意事項

- **HTTPS 才能開鏡頭**（`localhost` 例外）——所以手機一定要走 Tunnel 或自簽憑證。
- 要使用者手勢（按「開啟鏡頭」）才能播放影片與請求螢幕常亮；建議橫放；預設後鏡頭，可切換。
- 效能：先用 `full`；手機推論低於 `source.remote.lite_below_fps`（15）自動換 `lite`。GPU 建立失敗退 CPU。除錯可在網址加 `&model=lite`、`&delegate=cpu` 強制指定。
- 右下角每 5 秒更新 fps、往返延遲、模型與 GPU/CPU。
- 斷線：手機每秒重連；網路短暫卡住時最多積 512 KB 再丟幀。筆電超過 2 秒沒資料 → 「鏡頭重試中」（沿用既有 UI），恢復後同一組繼續。
- iOS 切到背景會停掉鏡頭；回到頁面時自動重開。
- iOS 與 Android 用同一套標準 API（`requestVideoFrameCallback`，沒有時退回 `requestAnimationFrame`）；**Android 沒有實測過**。
- 從聊天軟體點連結會被瀏覽器標成 cross-site，`/cam` 的 GET 特別放行；其他頁面照擋。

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
- 手機只當「第二螢幕」：手機頁沿用 `/ws/cam` 的下行事件（計數、相位、提示），不開鏡頭；鏡頭仍是筆電。
- **手機頁不能直接用 `/live`**：它靠 SSE，而 Quick Tunnel 不支援 SSE。要用 WebSocket，並在 `web/access.py` 放行新頁面。
- 這樣「掃 QR 就能參與」的體驗保留，風險低（W3 的響應式版面＋Tunnel）。

## 8. 測試

| 測試 | 內容 |
|---|---|
| `test_remote_source.py` | golden 經協定重播：時間原點相同時整份摘要**逐位元相同**，次數等於直接重播（**最重要的回歸測試**） |
| 同上 | 隨機延遲 20–120 ms＋1% 的 0.6 秒卡頓（5 組亂數）：深蹲仍是 7/10；對照組改用到達時間就會數錯 |
| 同上 | 斷線重連（手機時鐘完全不同）：計數保留、時間戳遞增、錄檔沒有影片且可重播；沒有影像時的疊圖、亮度；壞資料 |
| `test_remote_routes.py` | 非本機 Host 的允許清單、token、Origin、旗標關閉；WebSocket 協定與壞資料；第二支手機接手；Content-Type；vendor 雜湊；真的 uvicorn 升級連線 |
| 實機（U） | iPhone：開鏡頭、3 下深蹲、開飛航模式 5 秒再恢復、關頁 → 筆電顯示重試 |

自動測試**不包含**瀏覽器裡的 JavaScript 與真實 Tunnel，這兩項只能靠實機。

## 9. 下一步

W1 已完成（tag `v4-cp2`），等 iPhone 實測結果：
- 通過 → 把 `features.phone_camera` 改成預設開啟，接 X1、C1；W2 再補 QR、`tools/tunnel.ps1`、架機提示。
- 不通過 → 先用 `&model=lite`、`&delegate=cpu` 各試一次並記下右下角的數字，再決定修正或走 §7。
