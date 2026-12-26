> **舊文件。** 這份 README 說明 v1 到 V3（2026 年 11–12 月）。目前版本請看 [README.zh-TW.md](../../README.zh-TW.md)。下面的連結可能已經失效。

# coach — 單鏡頭徒手訓練教練

[English](README.md)

> **狀態：v1 MVP（`v1` 分支，程式碼包 A → C，2026 年 11 月）**。伏地挺身、深蹲、棒式共 13 張變化卡；
> 用鏡頭確認的處方迴圈（四個旋鈕）；三個安全偵測器；中英雙語語音；全程滑鼠的網頁介面；
> 以及把錄檔變成英文報告的評測工具。360 個自動測試在 Windows 與 Ubuntu 的 CI 上全部通過。
> 真人評測的數字正在收集中（見 [§8 評測](#8-評測)——標 ⟨TBD⟩ 的格子由 `tools/mvp_report.ps1` 自動填入）。

筆電鏡頭看著您做伏地挺身、深蹲或棒式。您先選一張**變化卡**（例如「手撐椅子的上斜伏地挺身」），
教練用語音告訴您怎麼擺、**用鏡頭確認**您真的照做、**只計算**達到這張卡標準的次數，並在姿勢變危險時
不到一秒就提醒您——中文（台灣）或英文都可以。全部在一台 Windows 筆電上本機執行：
不需要 GPU、不需要雲端服務，執行時也不使用任何語言模型。

---

## 目錄

1. [功能](#1-功能)
2. [需求](#2-需求)
3. [安裝（Windows、PowerShell、uv）](#3-安裝windowspowershelluv)
4. [怎麼用](#4-怎麼用)
5. [變化卡](#5-變化卡)
6. [運作原理](#6-運作原理)
7. [錄檔、重播與黃金錄檔](#7-錄檔重播與黃金錄檔)
8. [評測](#8-評測)
9. [設定](#9-設定)
10. [測試與 CI](#10-測試與-ci)
11. [目錄結構](#11-目錄結構)
12. [疑難排解](#12-疑難排解)
13. [路線圖](#13-路線圖)
14. [已知限制](#14-已知限制)
15. [文件索引](#15-文件索引)
16. [隱私、授權與致謝](#16-隱私授權與致謝)

---

## 1. 功能

| 功能 | 您會看到／聽到什麼 | 程式在哪裡 |
|---|---|---|
| **變化卡** | 13 張 MVP 卡（伏地挺身 5、深蹲 4、棒式 4）：會動的示範人偶、正反面肌群圖（含證據等級）、做法、注意事項、鏡頭擺位圖 | `catalog/*.yaml`、`knowledge/packs/`、`src/coach/build/` |
| **架機檢核** | 七格（全身入鏡、距離、相機水平、視角、光線、保持不動、單人）；失敗的格子直接顯示實際數值與合格範圍，例如「亮度 38，需要 ≥ 45」 | `src/coach/engine/setup_check.py`、`src/coach/app/setup_text.py` |
| **處方迴圈（K1–K4）** | 語音說明怎麼擺；進入起始姿勢後量靜態旋鈕（K1 傾斜、K2 寬度、膝著地）；每一下結束檢查 K3 幅度、K4 節奏；一次只修一件事 | `src/coach/engine/prescription.py` |
| **嚴格計數** | 半程、彈震、過快、有安全問題的那一下都不算；棒式計「有效張力時間」 | `src/coach/engine/fsm.py`、`hold.py` |
| **安全警告** | 伏地挺身塌腰、深蹲膝內夾、棒式塌腰——先響 80 ms 警示音，緊接著短句語音 | `src/coach/engine/detectors/` |
| **雙語語音** | 97 句 × 中英文，建置時用神經語音預先合成；隨時切換語言 | `knowledge/cues/`、`i18n/`、`src/coach/audio/` |
| **網頁介面** | 首頁 → 動作 → 卡片 → 執行中 → 結算，全程滑鼠；開機自檢、站立校準、錄播模式、評審模式 | `src/coach/web/` |
| **錄檔與評測** | 每一組都錄（骨架、事件、可選影片）；可用現在的程式重播，並對照人工標註的正確答案 | `src/coach/recording/`、`src/coach/eval/`、`tools/eval.py` |

### Mentor 對 MVP 的四條承諾

| 承諾 | 怎麼實作 | 怎麼驗證 |
|---|---|---|
| **安全警告**的測試與驗證 | 三個偵測器：相位閘門、視角合約、以時間計的確認窗、冷卻；每一段都記時間戳 | 合成注入測試；`tools/eval.py safety`（每一下的精確率／召回率、延遲分段） |
| **雙語語音** | 預合成的 edge-tts 神經語音（SAPI 備援）、WASAPI 低延遲播放 | i18n 一致性測試、WAV manifest 驗證、實機播放紀錄 |
| **計數機制** | `RepFSM`（遲滯、最小停留、ROM 閘門、違規旗標）；棒式用 `HoldFSM` | FSM 單元測試、合成端到端測試、`tools/eval.py counting` 對照正確答案 |
| 伏地挺身與深蹲的**四旋鈕處方迴圈，在鏡頭上驗證** | 卡片驅動的旋鈕、依視角合約決定能不能判斷、兩段式深蹲擺位 | `test_prescription*.py`、`tools/eval.py prescription` |

---

## 2. 需求

| | 最低 | 開發／Demo 機 |
|---|---|---|
| 作業系統 | Windows 10/11（Demo 平台）；Ubuntu 可跑測試與 CI | Windows 11 |
| CPU | 近年的 x86-64 即可（MediaPipe 用 CPU／XNNPACK） | AMD Ryzen AI 9 465——姿勢推論約 18 ms／幀 |
| GPU | 不需要 | RTX 5070 Laptop 8 GB（MVP 沒用到） |
| 鏡頭 | 內建或 USB webcam，720p @ 30 fps | 內建 FHD 鏡頭，以 MSMF 開成 1280×720 @ 30 |
| 音訊 | 任何輸出裝置；自動優先用 WASAPI | Realtek 內建喇叭 |
| 場地 | 人與鏡頭距離約 2.5–3 m | — |
| Python | 3.11（由 **uv** 管理；不用 conda） | — |
| 終端機 | PowerShell 7（不用 WSL） | — |

不使用 Docker。只有第一次需要網路：安裝套件、下載姿勢模型、合成語音。

---

## 3. 安裝（Windows、PowerShell、uv）

### 3.1 一鍵初始化（第一次）

```powershell
git clone https://github.com/JoeyHuang329/I2P_Final_Project.git D:\Projects\coach
Set-Location D:\Projects\coach
git switch v1                                     # W10 之前 MVP 都在 v1 分支
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1
```

`bootstrap.ps1` 可以重複執行，它會：

1. 用 winget 安裝 Git、uv、VC++ 執行階段（`-SkipWinget` 跳過）；
2. 偵測 **Smart App Control**：開著的話改用 python.org 有簽章的 Python 3.11，而不是 uv 下載的；
3. 設定使用者環境變數 `COACH_DATA_DIR`（錄檔、校準、語音快取）與 `COACH_MODELS_DIR`（模型），預設在 `D:\proj\` 底下；
4. 完全依照 `uv.lock` 建 `.venv`，並確認 `ssl`、`cv2`、`mediapipe` 都能 import；
5. 下載 MediaPipe Pose Landmarker 模型，並用 `models/models.lock.json` 驗 SHA-256；
6. 跑測試。

跑完請**開新的終端機**，環境變數才會生效。

### 3.2 手動安裝

```powershell
uv sync --locked                                  # 執行期套件＋dev 群組（pytest、ruff、matplotlib、pandas、httpx）
uv run python tools/fetch_models.py --variant full
$env:COACH_DATA_DIR = "D:\proj\data"              # 選填；預設 .\data
$env:COACH_MODELS_DIR = "D:\proj\models"          # 選填；預設 .\models
```

### 3.3 語音（第一次，以及改過任何提示文字之後）

```powershell
uv sync --locked --group tts                      # edge-tts（Windows 另加 comtypes 給 SAPI 用）
uv run python -m coach.build cues                 # 97 句 × 2 語言；edge-tts 失敗會自動改用 SAPI
uv sync --locked                                  # 再把建置用的群組拿掉
```

WAV 檔與 `manifest.json`（每個檔案與其文字的 SHA-256）存在 `<COACH_DATA_DIR>\cache\audio\<語言>\`。
執行時若缺檔，引擎改播警示音，首頁自檢會亮紅燈。

### 3.4 驗收

```powershell
uv run python -m pytest -q                        # 360 passed、2 skipped（約 2–4 分鐘）
uv run python -m ruff check src tests tools       # All checks passed!
uv run python tools/env_report.py                 # 作業系統、CPU、鏡頭、音訊、套件版本
```

> 一律用 **`uv run python -m …`**，不要 `uv run pytest` 或 `uv run coach`：Smart App Control 會擋
> `.venv\Scripts\` 裡未簽章的 `.exe` 啟動器。

---

## 4. 怎麼用

### 4.1 網頁介面（建議）

```powershell
uv run python -m coach.web                        # 自動開 http://127.0.0.1:8765/
# 或直接雙擊 tools\setup\start_coach.cmd
```

1. **首頁**——開機自檢（卡片、知識、卡片圖片、語音快取、姿勢模型、鏡頭、校準、字型、資料資料夾）應該全綠；
   紅燈會附上修復步驟。
2. **站立校準**——面對鏡頭站直約 3 秒。它會記下相機翻滾角、重力方向、您的肩寬／軀幹長參考比；
   之後每一組都會自動載入。*鏡頭一移動就要重做。*
3. **選動作 → 選卡片**——看完卡片，需要的話勾「慢慢下」（K4），按**開始**。
4. **執行中**——架機清單變綠（站好不動 1 秒）→ 介紹這張卡 → 您進入起始姿勢 → 靜態旋鈕確認
   （或聽提示修正）→ 開始計數。
5. **結算**——有效／嘗試次數、每一下為什麼不算、各旋鈕符合度、安全提醒、肌群圖。

其他：**錄播模式**（首頁 → 選一段錄檔；同一條管線，不用鏡頭）、**切換語言**（右上角；畫面與語音一起換）。

```powershell
uv run python -m coach.web --profile judge        # 評審模式：預覽只畫骨架、閒置 60 秒回首頁
uv run python -m coach.web --profile synthetic    # 沒有鏡頭：由合成人偶示範這張卡
uv run python -m coach.web --lang en --port 8766
```

### 4.2 命令列（OpenCV 視窗）

```powershell
uv run python -m coach --list-variations
uv run python -m coach --variation pu_incline --subject s01
uv run python -m coach --variation sq_std --slow --condition "error:K4+K3"      # condition = 您被要求做什麼
uv run python -m coach --variation pu_std --calib "$env:COACH_DATA_DIR\calib\last_standing.json"
uv run python -m coach --exercise plank --view lateral --lang en
uv run python -m coach --profile synthetic --variation pu_narrow                 # 不用鏡頭，有已知真值
```

視窗按鍵：`c` 站立校準、`l` 切換語言、`a` 靜音、`s` 截圖（存到 `<COACH_DATA_DIR>\screens\`）、
`m` 鏡像、`r` 原始骨架、`p` 效能報告、`q`／`Esc` 結束。每組結束時會問 RIR（還能做幾下），直接 Enter 可略過。

### 4.3 架機檢核醫生（純文字逐格診斷）

```powershell
uv run python tools/setup_doctor.py --variation pu_std --seconds 30
uv run python tools/setup_doctor.py --variation pu_std --scenario T3     # 先印出測試情境 T3 的做法
```

```
t=  3.5  ✓全身入鏡 ✓距離 ·相機水平 ✓視角 ✓光線 ✗保持不動 ·單人  | 保持不動：身體還在動，停住約 1 秒 · 抖動 0.052，需要 ≤ 0.030
```

結束時印出每一格「失敗的時間比例」，以及第一次「全部通過並維持 1 秒」發生在第幾秒。
[`docs/setup_test_scenarios.md`](docs/setup_test_scenarios.md) 有 15 個刻意讓某一格變紅的情境
（揮手、關燈、走出畫面……）。

---

## 5. 變化卡

所有門檻都在 `catalog/*.yaml`（卡片覆寫）與 `config/defaults.yaml`（預設值）。角度單位為度。
「擺位」指人相對鏡頭的方位角 |φ|：0° = 正對鏡頭、90° = 正側面。

### 伏地挺身——計數訊號：2D 肘角（肩–肘–腕）

| 卡片 | 擺位 | 頂端／開始下降／底部進入／底部離開 | K1 傾斜（腳尖→手腕） | K2 寬度 | K3 底部 | 安全 |
|---|---|---|---|---|---|---|
| `pu_wall` 扶牆 | 側面 65–90° | 160 / 150 / 100 / 110 | 45–80° | — | ≤ 100° | PU_SAG |
| `pu_incline` 手撐椅子 | 側面 | 160 / 150 / 95 / 105 | 10–32° | — | ≤ 95° | PU_SAG |
| `pu_knee` 跪姿 | 側面 | 160 / 150 / 90 / 100 | −8–10°＋膝著地 | — | ≤ 90° | PU_SAG（肩–髖–膝） |
| `pu_std` 標準 | 側面 | 160 / 150 / 90 / 100 | −8–10° | — | ≤ 90° | PU_SAG |
| `pu_narrow` 窄距 | 斜側偏側面 45–65° | 150 / 140 / 95 / 105 | — | 腕距 ÷ 肩距 0.4–0.8 | ≤ 95° | PU_SAG |

### 深蹲——計數訊號：2D 膝角（髖–膝–踝）；兩段式擺位

先**面對**鏡頭量站距，教練說「請轉成側面」後再從側面計數。

| 卡片 | 架機擺位 → 計數擺位 | 頂端／開始下降／底部進入／底部離開 | K2 踝距 ÷ 肩距 | K3 底部 |
|---|---|---|---|---|
| `sq_chair` 坐椅 | 正面 0–25° → 側面 65–90° | 165 / 155 / 115 / 125 | 0.9–1.4 | 85–115°（碰到椅緣） |
| `sq_std` 標準 | 正面 → 側面 | 165 / 155 / 95 / 105 | 0.9–1.4 | ≤ 95° |
| `sq_wide` 寬距 | 正面 → 側面 | 165 / 155 / 100 / 110 | 1.4–2.0 | ≤ 100° |
| `sq_split` 分腿蹲 | 側面（單段） | 150 / 140 / 100 / 110（前腳膝角，3D） | 前後距 ÷ 腿長 0.8–1.3 | ≤ 100° |

### 棒式——計有效張力時間，訊號：帶正負號的身體線角度（+ = 塌腰、− = 翹臀）

| 卡片 | 擺位 | 合格帶 | 安全 |
|---|---|---|---|
| `pl_std` 前臂棒式 | 側面 | −10° … +8° | PL_SAG（> 8°） |
| `pl_knee` 跪姿棒式 | 側面 | −10° … +8°（肩–髖–膝） | PL_SAG |
| `pl_long` 長槓桿 | 側面 | −10° … +8° | PL_SAG |
| `pl_side` 側棒式 | 正面 | −10° … +8° | — |

**K4 節奏**（所有計次卡）：開啟「慢慢下」時，每一下的離心（往下）要 2.5–4.0 秒。

---

## 6. 運作原理

### 6.1 管線

```
鏡頭（MSMF 1280x720@30）─► 擷取執行緒（perf_counter 時間戳）
  └─► Tier1Pipeline
        MediaPipe Pose Landmarker（full、CPU）─► 33 個 2D 關鍵點＋world 3D＋可見度
        翻滾角校正 · 尺度（軀幹長） · 視角 φ（三種估計融合，每組凍結）
        One Euro 濾波：穩定支線（計數、顯示）／低延遲支線（安全偵測）
        特徵層：有名字、有單位、可回傳「量不到」的特徵（肘角、身體線、寬度比……）
  └─► SetSession（每一組一個）
        架機檢核（7 格）─► 處方（setup → prescribe → [turn] → counting）
        RepFSM／HoldFSM · 安全偵測器（相位閘門、視角合約、確認窗、冷卻）
        CuePolicy ─► AudioEngine（預合成 WAV、PortAudio callback、WASAPI）
  └─► Recorder：tier1.npz（骨架）、events.jsonl、meta.json、video.mp4（可選）
網頁：FastAPI ── EngineService（背景執行緒跑上面整條）── MJPEG 預覽＋SSE 狀態
```

### 6.2 關鍵設計（問題 → 選擇 → 理由）

| 問題 | 選擇 | 理由（比較過的方案） |
|---|---|---|
| 在筆電 CPU 上即時取得全身關鍵點，**包含腳**（K1 是腳尖到手腕的連線） | **MediaPipe Pose Landmarker（BlazePose full）**：33 點含腳跟、腳尖，另有 world 3D | MoveNet／YOLO-pose 只有 COCO 17 點、沒有腳；OpenPose 太重且限學術授權；RTMPose／RTMW 要 GPU（保留為可選、預設關閉的 Tier 2） |
| 關鍵點抖動 vs. 警告延遲 | **One Euro 濾波**，先除以軀幹長再濾，分**兩條支線**（計數 mincutoff 1.0、安全 3.0） | 卡爾曼需要運動模型；移動平均延遲固定 |
| 單一 2D 鏡頭量到的角度會隨人的朝向改變 | 估計方位角 φ、**每組凍結**，並查**視角合約**（`knowledge/view_contract.yaml`）：每個量測在哪個 φ 區間可信、降級或關閉 | 合成掃描（`tools/view_sweep.py`）：2D 寬度比在 0–55° 穩定、2D 關節角要 ≥ 55–60°、world 3D 雜訊太大 |
| 深蹲站距要正面看、深度要側面看 | **兩段式深蹲**：正面量站距 →「請轉成側面」→ 計數 | 沒有任何單一角度兩者都過（45° 時 3D 膝角誤差 10.4° > 8°、3D 站距誤差 0.48 > 0.15） |
| 寬度旋鈕（手、腳） | **2D 比值**（腕距 ÷ 肩距、踝距 ÷ 肩距） | 兩段距離都在身體左右軸上，人轉向時一起縮短，比值幾乎不變 |
| 「這一下算不算」 | 純函數式**有限狀態機**：遲滯、最小停留、ROM 閘門（半程）、違規旗標；伏地挺身另有姿勢閘門 | 結果確定、可用合成訊號單元測試、可在錄檔上重跑 |
| 修正提示不能太多、不能懲罰使用者 | 處方迴圈：**一次只修一件事**；進入起始姿勢才量（0.5 秒中位數）；看不到就記「無法判斷」；**不符照樣計數**（裁決 D8） | — |
| 警告要快、但不能亂喊 | 以時間計的**確認窗**（80–120 ms）、相位閘門、4 秒冷卻；降級視角閾值 × 1.25 | 用幀數計的窗會隨幀率變動 |
| 語音要快、每次一致、離線可用 | 建置時**預合成** 97 句（edge-tts 神經語音，SAPI 備援）；執行時從記憶體經 PortAudio callback 播放 | 執行期雲端 TTS 多 300–800 ms 且需網路；執行期不用 LLM |
| 全程滑鼠又不犧牲延遲 | 鏡頭由 Python 擁有，瀏覽器只是**顯示器**（伺服器端 MJPEG＋SSE）；Jinja 伺服器端渲染，約 75 行 JS | getUserMedia／WebRTC 多一段編碼與網路；SPA 多一套前端工具鏈 |
| 要能在評審的筆電上證明改對了 | 可調的都在 YAML；**Replay-first** 評測；黃金錄檔在測試裡 | — |

### 6.3 安全偵測器

| 代碼 | 動作 | 訊號 | 閾值（可信／降級） | 確認窗 | 可信視角 |
|---|---|---|---|---|---|
| `PU_SAG` | 伏地挺身 | 身體線角度（跪姿：肩–髖–膝） | > 10° ／ > 12.5° | 100 ms | 65–90°（降級 40–65°） |
| `SQ_VALGUS` | 深蹲 | 膝距 ÷ 踝距，相對本組站姿基準的下降比例 | ≥ 25% ／ ≥ 31% | 120 ms | 0–25°（降級 25–50°） |
| `PL_SAG` | 棒式 | 身體線角度 | > 8° ／ > 10° | 80 ms | 65–90°（降級 45–65°） |

偵測到就把這一下標成無效，並播放 L0 提示（警示音＋語音），會中斷較低優先的語音。
兩段式深蹲是從側面計數，所以 `SQ_VALGUS` 在那時刻意不說話（「看不到就不說」）。

### 6.4 延遲是量出來的，不是假設的

每次警告都記 `t_onset` → `t_confirm` → `t_decided` → `t_request` → `t_first_write` → DAC 延遲。
`tools/latency_report.py --latest` 與 `tools/eval.py safety` 會把時間拆成「刻意的確認窗」與「處理＋音訊」。
Demo 筆電上光是音訊部分：送出 → 第一個樣本寫入約 8 ms（P50）＋ DAC 緩衝約 11 ms。

---

## 7. 錄檔、重播與黃金錄檔

每一組寫到 `<COACH_DATA_DIR>\sessions\<日期>_<時間>_<受試者>_<動作>_<視角>\`：

| 檔案 | 內容 |
|---|---|
| `tier1.npz` | 每一幀的原始關鍵點、可見度、world 3D、時間戳 |
| `events.jsonl` | 相位變化、每一下、旋鈕檢查、偵測、提示（含延遲時間戳） |
| `meta.json` | 程式版本（`<版本>+g<sha>`）、卡片、condition、開始時的校準、設定快照、摘要 |
| `video.mp4` | 可選；永遠不進 Git |

```powershell
uv run python -m coach --profile replay --set source.replay.session="D:\proj\data\sessions\<資料夾>"
uv run python tools/eval.py replay <資料夾>               # live vs. replay、每一下的最低角度
uv run python tools/golden.py add "<錄檔資料夾>" --name s01_pu_incline_demo --expect-valid 3 --expect-attempted 5
uv run python tools/golden.py check                       # 重播所有黃金錄檔
```

黃金錄檔（`tests/data/golden/`）只留**骨架**、您自己數的預期結果、卡片與 K4 開關；
`tests/test_golden.py` 每次跑測試都會重播。

---

## 8. 評測

評測用**現在的程式**重播您的錄檔（套用錄製當時的卡片、K4 開關與校準），再和人工填寫的正確答案比對。

```powershell
uv run python tools/eval.py gt-template --since 2026-11-23          # 替新錄檔各加一列空白
uv run python tools/eval.py gt-set <資料夾> --attempted 8 --valid 4 --faults "3:PU_SAG;6:PU_SAG"
uv run python tools/eval.py gt-set <資料夾> --knobs "incline=22"     # 選填：量角器或手機水平儀
pwsh tools/mvp_report.ps1                                            # 測試＋計數＋處方＋安全＋延遲
```

| 產出 | 內容 |
|---|---|
| `docs/mvp/ground_truth.csv` | 受試者**被要求做什麼**、實際做了什麼（不是系統說了什麼） |
| `docs/mvp/eval/counting.md`＋`figs/` | 真實 vs. 重播 vs. 現場的次數；每一下最低角度的長條圖（含門檻） |
| `docs/mvp/eval/prescription.md` | 處方確認率與時間；K1／K2 與實測的誤差 |
| `docs/mvp/eval/safety.md` | 每個偵測器每一下的 TP／FP／FN；延遲分段（目標：確認 → 出聲 ≤ 200 ms） |
| `docs/mvp/MVP_REPORT.md` | 英文總表：每條承諾 × 指標 × 目標 × 結果 |

驗收目標在收集任何真人資料**之前**就定下（裁決 I-5），例如：≥ 80% 的組有效次數完全正確、
每下錯誤率 ≤ 10%、≥ 90% 的組處方確認成功、警告 P95 ≤ 200 ms。

目前數字：**⟨TBD⟩**——MVP 的 7 段錄製（`docs/runbook_v1_day2.md` §4）進行中。
合成資料：測試裡所有端到端情境（正確動作、半程、注入塌腰與膝內夾、兩段式深蹲、慢慢下）都得到預期的次數與警告。

---

## 9. 設定

設定分層、而且嚴格（未知的鍵會報錯）：

```
config/defaults.yaml  →  config/profiles/<profile>.yaml  →  使用者檔（--user）  →  --set key=value
```

| Profile | 用途 |
|---|---|
| `laptop_demo` | 內建鏡頭 index 0（MSMF），MediaPipe full on CPU |
| `judge` | 給評審的網頁：預覽只畫骨架、閒置 60 秒回首頁、不顯示除錯控制 |
| `synthetic` | 用參數化人偶取代鏡頭（測試、沒有鏡頭時的 Demo） |
| `replay` | 重播錄檔；不再錄一次 |
| `headless_eval` | 離線影片、無視窗 |
| `gpu_full` | 實驗用（可選的 Tier 2） |

```powershell
uv run python -m coach --print-config                                   # 合併後的設定＋套用了哪幾層
uv run python -m coach --variation pu_std --set engine.fsm.pushup.bottom_enter=95
uv run python -m coach --set setup.max_jitter=0.04 audio.cooldown_s=6
```

要改什麼、去哪裡改：

| 想改 | 編輯 |
|---|---|
| 某張卡的旋鈕範圍、FSM 門檻、偵測器 | `catalog/<動作>.yaml` |
| 預設的 FSM／偵測器／架機檢核／音訊參數 | `config/defaults.yaml` |
| 每個量測信任哪些視角 | `knowledge/view_contract.yaml` |
| 語音與畫面文字 | `knowledge/cues/<語言>.yaml`、`i18n/<語言>.yaml`（之後重新合成語音） |
| 肌群、證據、做法 | `knowledge/packs/*.yaml`（用 `uv run python -m coach.kb validate <檔案>` 驗證） |

---

## 10. 測試與 CI

```powershell
uv run python -m pytest -q                                      # 不需要鏡頭與模型檔的全部測試
$env:COACH_TEST_CAMERA = 1; uv run python -m pytest -m camera   # 接真的鏡頭
```

| 層 | 例子 |
|---|---|
| 單元 | 用合成訊號測 FSM、One Euro、幾何、特徵、架機檢核 |
| 合約 | `src/` 裡沒有寫死的中文字串、兩語言的提示 ID 與佔位符一致、設定 schema、知識包驗證 |
| 端到端（合成人偶） | 每張卡走完整條管線，含注入錯誤、兩段式轉身、慢慢下、網頁介面、評測工具 |
| 黃金錄檔 | 真人骨架＋人工數的答案 |

測試不會寫進您真正的 `COACH_DATA_DIR`（自動導到暫存資料夾）。GitHub Actions 在每次推到 `main` 與 `v1` 時，
於 `windows-latest` 與 `ubuntu-latest` 跑 lint、測試，以及 CLI／網頁／知識包的冒煙檢查。
每個程式碼包交付前，也都在乾淨 clone 套上 patch 後跑過全部測試。

---

## 11. 目錄結構

```
catalog/            變化卡（pushup、squat、plank）
config/             defaults.yaml＋profiles/
knowledge/          view_contract.yaml、cues/（zh_TW、en）、packs/（知識包）、muscles.yaml、kb_rules.yaml
i18n/               介面文字（zh_TW、en）
assets/bodymap/     自繪的肌群圖多邊形
src/coach/
  core/             設定、registry、路徑、profiler、版本
  perception/       PoseFrame、骨架索引、模型檔、Tier 1 後端
  source/           鏡頭（API／index 自動退回）、影片、合成、重播
  filtering/        One Euro 濾波
  geometry/         角度、尺度、站立校準、視角方位角
  features/         有名字、可回傳 None 的特徵
  engine/           RepFSM、HoldFSM、處方迴圈、架機檢核、視角合約、detectors/
  audio/            WAV 工具、提示庫、低延遲音訊引擎
  recording/        錄檔與讀檔
  sim/              參數化合成人偶（測試與掃描的真值）
  app/              管線、SetSession、OpenCV 視窗、疊圖、EngineService、自檢
  web/              FastAPI、模板、靜態檔、產生的卡片圖
  kb/               知識包 schema、驗證、合併、CLI
  build/            肌群圖、示範人偶 GIF、語音合成
  eval/             正確答案、重播、計數／處方／安全評測、MVP 報告
tools/              量測、評測、維護腳本；setup/*.ps1、*.cmd
tests/              pytest（＋data/golden/）
docs/               runbook、devlog、mvp/（掃描、報告、正確答案）、setup/、en/
data/  models/      不進 Git（只有 README 與 models.lock.json）
```

---

## 12. 疑難排解

| 症狀 | 可能原因 | 處理 |
|---|---|---|
| 房間很亮「光線」卻紅 | 亮度**只算您身上**：深色衣服、窗戶在身後 | 從鏡頭這一側補光；穿淺色衣服 |
| 「保持不動」一直撐不到綠 | 任何動作（連轉頭看螢幕）都會讓 1 秒重新計時 | 停住約 1 秒；見情境 T2／T3 |
| 「全身入鏡」紅：*太靠近畫面邊緣：左腳踝* | 某個看得到的關節離畫面邊緣不到 3% | 往畫面中央移 |
| 趴下做伏地挺身後「距離」紅 | 趴下時身體是橫的，佔畫面比例變小 | 架機檢核請**站著**做；趴下後由處方確認接手 |
| 處方一直不確認 | 還沒進入起始姿勢（它會等）或某個旋鈕超出範圍 | 照語音修正；10 秒後照樣開始計數 |
| 每一下都是半程 | 視角在可信區間邊緣，或門檻不適合您 | 再側身一點（用醫生看 φ）；用 `tools/eval.py replay` 對照 |
| 沒有語音、只有嗶聲 | 語音快取缺檔或過期 | `uv run python -m coach.build cues`；看首頁自檢 |
| 鏡頭打不開 | 被其他程式佔用（Teams、LINE），或 Windows Studio Effects 開著 | 關掉那個程式；關閉 Studio Effects；`uv run python tools/camera_probe.py` |
| `os error 4551`／`unknown url type: https` | Smart App Control 擋了 uv 的 Python | 重跑 `bootstrap.ps1`（改用有簽章的 Python）；一律 `uv run python -m …` |
| `address already in use` | 舊的網頁伺服器還在 | 關掉它，或 `--port 8766` |

更多：[`docs/setup/06_windows_troubleshooting.md`](docs/setup/06_windows_troubleshooting.md)、
[`docs/en/setup_quickstart.md`](docs/en/setup_quickstart.md)（英文）。

---

## 13. 路線圖

| 階段 | 目標 | 關卡 |
|---|---|---|
| **一、MVP 收尾**（現在） | 每條承諾都有一個真人數字；Demo 預演過；tag `v0.9.0-mvp` | `MVP_REPORT.md` 只剩「之後才有」的 ⟨TBD⟩ |
| **二、產品完整**（W8） | 鏡頭常駐、首次使用引導、反射提示改短、再 3 張卡（`pu_decline`、`sq_narrow`、`pl_leglift`）、組員知識包 | 陌生人不看說明 5 分鐘內完成一組 |
| **三、驗證批次**（W9） | 其餘錄製、InfiniteRep 公開資料、用真人資料重算視角合約、調門檻（只改 YAML） | `docs/report/eval.md` 定稿 |
| **四、Reproduction**（W9–W10） | 架構導覽、8 題計時改碼演練、乾淨電腦從零安裝 | 模擬抽考 3 題在目標時間內 |
| **五、交付**（W10） | 英文報告、3 分鐘影片、`v1` → `main`、tag `v1.0.0` | Demo 前檢查表全過 |

---

## 14. 已知限制

- 目前只有一位受試者、一個房間、一顆筆電鏡頭；數字還不能推論到其他體型。
- 視角合約的區間來自合成掃描與假設的雜訊模型；之後會用真人錄檔重算。
- 膝內夾只有合成證據（兩段式深蹲從側面計數，側面看不到）。
- 鏡頭曝光到擷取的延遲（約 1–2 幀）軟體看不到，需要高速攝影。
- 「保持不動」目前混合了關鍵點雜訊與真正的動作；6 句反射提示超過 1.5 秒；每一組都重新開鏡頭（約 1.5 秒）。
  三者都排在第二階段。
- GPU 與 NPU 沒有使用；細部感知（手指、肩胛、骨盆後傾）不在 v1 範圍。

---

## 15. 文件索引

| 文件 | 語言 | 內容 |
|---|---|---|
| [`docs/runbook_v1_day2.md`](docs/runbook_v1_day2.md) | 中文 | **目前的 runbook**：套用包 C、架機情境、7 段錄製、評測、黃金錄檔 |
| [`docs/setup_test_scenarios.md`](docs/setup_test_scenarios.md) | 中文 | 架機檢核 15 個測試情境與回報表 |
| `docs/runbook_v1_day1.md`、`docs/runbook_v1_day1_afternoon.md` | 中文 | 包 A、B：CLI 卡片、網頁、自檢 |
| `docs/devlog/v1_pack_a.md`、`v1_pack_b.md`、`v1_pack_c.md` | 中文 | 每個程式碼包的實作歷程與決定 |
| [`docs/mvp/view_sweep.md`](docs/mvp/view_sweep.md)、[`k1_sweep.md`](docs/mvp/k1_sweep.md) | 中文 | 視角合約與 K1 範圍背後的合成掃描 |
| [`docs/mvp/MVP_REPORT.md`](docs/mvp/MVP_REPORT.md) | 英文 | 自動產生的評測報告 |
| `docs/setup/00–07` | 中文 | 環境建置逐步說明（07 = 音訊與語音合成） |
| [`docs/conventions.md`](docs/conventions.md) | 中文 | 座標與正負號約定（英文版 `docs/en/conventions.md`） |
| [`docs/en/recording_format.md`](docs/en/recording_format.md) | 英文 | 錄檔格式 |
| `docs/runbook_w0_w1.md` … `runbook_w3.md` | 中文 | 第 0–3 週的 runbook |
| [`CHANGELOG.md`](CHANGELOG.md) | 英文 | 每個版本／程式碼包的變更 |

---

## 16. 隱私、授權與致謝

**隱私。** 錄檔、校準與語音快取都寫到 repo 之外的 `COACH_DATA_DIR`，永遠不 commit。受試者以代號
（`s01`……）識別。repo 裡的黃金錄檔只有骨架、沒有影像。網頁伺服器只聽 `127.0.0.1`。

**授權。** 課程期末專題（I2P）；專有，著作權屬作者所有。

**第三方軟體。** MediaPipe（Apache-2.0）、OpenCV contrib（Apache-2.0）、NumPy／SciPy（BSD）、Pillow（MIT-CMU）、
OmegaConf（BSD）、pydantic（MIT）、FastAPI／Starlette（MIT）、Uvicorn（BSD）、Jinja2（BSD）、
sounddevice／PortAudio（MIT）。僅建置時：edge-tts（Microsoft 線上服務的非官方客戶端——課程專題可用，
商業用途需替換）、Windows SAPI 語音。

**資料（規劃中，第三階段）。** InfiniteRep 合成運動影片（Infinity AI，CC BY 4.0）。
