# SPP Coach：單鏡頭徒手訓練教練

[English](README.md) · I2P 期末專題，第 21 組 · v4，2026 年 12 月

用筆電鏡頭（或手機）看您訓練。教練會教您怎麼擺姿勢、**用鏡頭確認**您真的照做、**只計算**達到標準的次數，告訴您某一下**為什麼不算**，並在姿勢跑掉時用語音提醒。支援繁體中文與英文。

計數和安全提示都是固定、可以測試的規則，**不需要語言模型、GPU 或網路**。

| 兩人同時對戰：筆電鏡頭＋手機 | 檢討這一組，標出量到的角度 |
|---|---|
| ![兩位玩家的分割畫面](docs/images/versus.png) | ![棒式檢討與身體線角度](docs/images/review.png) |
| **動作卡** | **「告訴教練你想練什麼」** |
| ![深蹲卡：準備姿勢與鏡頭位置](docs/images/card.png) | ![聊天排菜單](docs/images/chat.png) |

<sub>圖片用的是合成人偶，不是真人錄影。畫面可以切換成中文。</sub>

## 目錄

[功能](#功能) · [快速開始](#快速開始) · [手機鏡頭與多人遊戲](#手機鏡頭與多人遊戲) · [雲端版](#雲端版) · [動作](#動作) · [運作原理](#運作原理) · [驗證到什麼程度](#驗證到什麼程度) · [設定](#設定) · [測試](#測試) · [目錄結構](#目錄結構) · [疑難排解](#疑難排解) · [已知限制](#已知限制) · [文件](#文件) · [隱私與授權](#隱私與授權)

## 功能

| | 您會得到什麼 |
|---|---|
| **架機檢查** | 全身入鏡、距離、鏡頭水平、角度、光線、站穩。沒通過時會顯示量到多少、需要多少 |
| **嚴格計數** | 半程、彈震、不安全的次數都不算。棒式只算姿勢合格的秒數，躺在地上不算 |
| **說得出原因** | 不算的那一下，會顯示量到多少、需要多少、是哪個關節 |
| **安全提示** | 伏地挺身與棒式塌腰時，先嗶一聲，再用語音提醒 |
| **檢討影片** | 重播骨架、角度與門檻線，可以慢動作，也能下載有標註的影片 |
| **課表** | 用一週計畫，或直接說「練腿，15 分鐘，膝蓋不舒服」排出菜單，之後自動執行：組數、自動停、休息倒數 |
| **進步** | 達標後可以繼續做拿加成；個人標準會自動調整；每位玩家有自己的經驗值、等級與歷史 |
| **多人遊戲** | 接力打 Boss、限時賽、耐久賽；第二個人可以用手機同時對戰 |
| **手機當鏡頭** | 掃 QR code 就能用。骨架在手機上算好，**影像不離開手機** |
| **帳號與雲端** | Google 登入或訪客，每個人只看得到自己的紀錄；附 Google Cloud Run 部署檔 |
| **選用的本機 AI** | 透過 Ollama 使用 Gemma 3 4B 或 GPT-OSS 20B（beta）講評做完的一組。沒有它也能完整使用 |

## 快速開始

需要 Windows 10/11、鏡頭與 PowerShell。Python 3.11 由 [uv](https://docs.astral.sh/uv/) 管理，不需要 conda、WSL 或 Docker。

```powershell
git clone https://github.com/JoeyHuang329/I2P_Final_Project.git D:\Projects\coach
cd D:\Projects\coach

# 只做一次：工具、環境變數、套件、姿勢模型、測試
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1
```

開一個**新的**視窗，產生語音檔（只做一次，需要網路）：

```powershell
uv sync --locked --group tts
uv run python -m coach.build cues
```

啟動：

```powershell
uv run python -m coach.web --profile demo          # 打開所有真人測過的功能
uv run python -m coach.web                         # 基本版，較新的功能都關著
```

瀏覽器會打開 `http://127.0.0.1:8765/`。按 `Ctrl+C` 結束。

1. 鏡頭放在約 3 公尺外、腰的高度，**側面**對鏡頭（開合跳是正面）。
2. 選動作，照「① 先這樣準備」的圖擺好，按開始。
3. 站穩到檢查變綠，開始做。
4. 在結算頁按「**檢討這一組**」。

**沒有鏡頭時**：在動作卡選用合成人偶試跑，或執行 `uv run python -m coach --profile synthetic --variation sq_std --headless --no-audio --no-record`。

<details><summary>手動安裝</summary>

```powershell
uv sync --locked
uv run python tools/fetch_models.py --variant full
$env:COACH_DATA_DIR = "D:\proj\data"        # 可省略，預設 .\data
$env:COACH_MODELS_DIR = "D:\proj\models"    # 可省略，預設 .\models
```
</details>

`installer/BodyweightCoach_V3_Setup.exe` 是較舊的 **V3** 桌面版，不包含 v4 的功能。

## 手機鏡頭與多人遊戲

```powershell
uv run python -m coach.web --profile demo           # 視窗 1
pwsh tools/tunnel.ps1                               # 視窗 2：需要 PowerShell 7 與 cloudflared
```

先開伺服器，再開 Tunnel。重開伺服器後，Tunnel 也要重開。

| 想做什麼 | 怎麼做 |
|---|---|
| 用手機當鏡頭 | 掃首頁的 QR code，按「開啟鏡頭」，再到筆電選動作，用手機鏡頭開始 |
| 一台筆電輪流玩 | 「多人遊戲」→ 輪流 → 新增玩家 → 開始。Boss 血量會接續 |
| 兩人同時對戰 | 「多人遊戲」→ 同時 → 第二個人掃**房間畫面**的 QR code，輸入名字，打開鏡頭 |

加入不需要帳號。經過 Tunnel 只能打開手機鏡頭與加入房間的頁面，其他頁面都是 Forbidden。手機用行動網路也可以，斷線後會自動接回來。

## 雲端版

`--profile cloud` 是同一套程式，但沒有「本機管理者」：每個人用 Google 登入或訪客身分，用自己裝置的鏡頭，只看得到自己的紀錄。

2026-12-26 首次部署到 Google Cloud Run。**雲端版沒有多人遊戲、檢討影片與本機 AI**，重新部署後紀錄是否保留也還沒確認。步驟、費用與停用方法見 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)（英文）與 [E15](docs/v4/E15_Google登入_雲端部署.md)（中文設計）。

## 動作

六大類、22 張卡，每張卡是 `catalog/` 裡的一段 YAML。

| 類別 | 卡片 | 鏡頭 | 狀態 |
|---|---|---|---|
| 深蹲 | 標準、坐椅子、寬站距、分腿 | 側面 | 標準深蹲用真人測過（筆電與手機） |
| 伏地挺身 | 扶牆、手撐椅子、跪姿、標準、窄距 | 側面（窄距：斜側面） | 真人用過，但沒有標註過的準確度數字 |
| 棒式 | 標準、跪姿、長槓桿 | 側面 | 標準棒式測過；另外兩張只用合成資料測過 |
| 開合跳 | 標準、踏步、交叉 | 正面 | 標準與踏步測過；交叉沒有留下數據 |
| 側棒式（beta） | 一張 | 正面 | 還沒驗證，不會排進自動菜單 |
| 波比跳（beta） | 標準、不跳、加伏地挺身 | 側面 | 還沒驗證，不會排進自動菜單 |
| 抬腿（beta） | 雙腿、單腿、屈膝 | 側面 | 真人測試效果不好（遠側腿被擋住），不會排進自動菜單 |

## 運作原理

```
鏡頭／手機／錄檔／合成人偶
   └─ 33 個身體關節點（MediaPipe Pose，CPU）          手機會自己做這一步
       └─ 平滑 · 視角 · 有名字的特徵（膝角、身體線、肩膀高度…）
           └─ 架機檢查 → 處方確認 → 計數（狀態機）→ 安全偵測
               ├─ 語音（事先做好的 WAV）
               ├─ 即時頁、手機、房間
               └─ 錄檔 → 檢討、歷史、評測
```

| 問題 | 選擇 | 為什麼 |
|---|---|---|
| 要在筆電 CPU 上即時抓關節，而且要有腳 | MediaPipe Pose Landmarker（33 點） | 常見的 17 點模型沒有腳；更大的模型需要 GPU |
| 這一下算不算？ | 狀態機：進入與離開用不同角度、最短時間、姿勢檢查 | 結果固定、可以測試，錄檔重播會得到同樣結果 |
| 單一鏡頭會讓角度失真 | 用「視角契約」列出從哪個方向可以相信哪個量測 | 看不準就不講，不亂猜 |
| 關節點會抖，但警告要快 | One Euro 濾波器分兩路 | 一路平滑用來計數，一路反應快用來提醒 |
| 躺著時身體也是一直線 | 棒式還要求肩膀明顯高於手肘 | 2026-12-26 真人測試發現：躺著被算了 31.3 秒，修正後是 0 秒 |
| 手機網路會延遲 | 每一幀都帶著手機擷取的時間 | 延遲不會改變節奏與次數 |
| AI 會編造內容 | 模型不決定組數次數、不參與計數，只能照固定格式回答；聊天中猜的部位要先問過使用者 | 每個 AI 功能都有規則版本可以代替 |
| 對外的 Tunnel 連到私人筆電 | `web/access.py` 一份允許清單，其他都是 403 | 新頁面沒登記，測試就不會過 |

十分鐘看懂程式：[docs/ARCHITECTURE_TOUR.md](docs/ARCHITECTURE_TOUR.md)（英文）。

## 驗證到什麼程度

合成測試只能證明邏輯正確，真人錄檔才能說明準不準，所以分開寫。

| 真人測試 | 結果 |
|---|---|
| 照標準做開合跳（標準 5 下、踏步 10 下） | 15 下全部算對 |
| 故意做錯的開合跳（2 組） | 沒有一下被誤算成有效 |
| 標準深蹲，一組長時間 | 30 下有效；多出來的一次嘗試是走回筆電 |
| 標準棒式，重播 7 段錄檔 | 躺著：31.3 秒 → 0 秒。其他錄檔最多少 0.96 秒，少掉的都不是標準棒式（準備或調整姿勢時） |
| iPhone 當鏡頭，Wi-Fi 與行動網路 | 計數正確，斷線後能接回 |
| 筆電與 iPhone 兩人同時對戰 | 完整跑完一場 |

**這些數字不能說明的事**：只有少數幾組，主要是同一個人、同一個房間。[docs/mvp/MVP_REPORT.md](docs/mvp/MVP_REPORT.md) 裡伏地挺身與安全提示的準確度目標仍然沒有數字。詳細內容見 [E09](docs/v4/E09_1226實測結果與修正.md) 與[問題紀錄](docs/v4/問題紀錄_coach.md)。

## 設定

`config/defaults.yaml` → `config/profiles/<名稱>.yaml` → `--set 鍵=值`。寫錯鍵名會直接報錯。

| 設定檔 | 用途 |
|---|---|
| `demo` | 打開所有真人測過的功能 |
| `preview` | 同上，再加 Google 登入 |
| `cloud` | 公開伺服器，沒有本機管理者 |
| `synthetic`、`replay` | 不用鏡頭；重播錄檔 |
| `judge` | 只顯示骨架，閒置時回首頁 |

```powershell
uv run python -m coach.web --set engine.fsm.squat.bottom_enter=85
```

常見的修改與證明方法：[docs/CHANGE_DRILLS.md](docs/CHANGE_DRILLS.md)。所有開關：[docs/flags.md](docs/flags.md)。

## 測試

```powershell
uv run python -m pytest -m "not camera and not model"
uv run python -m ruff check src tests tools
```

71 個檔案、1,252 個測試在 Linux 上通過（2026-12-26；另外 2 個因為需要硬體或檔案而跳過）。 推送到 `main`、`v4` 或開 Pull Request 時，GitHub Actions 會在 Windows 與 Ubuntu 上執行。測試不需要鏡頭、模型或 Ollama。三段合成的「黃金錄檔」在每次修改後，都必須得到完全相同的次數。

## 目錄結構

```
catalog/      動作卡                    config/    所有門檻、功能開關、設定檔
knowledge/    肌群、語音句子、視角契約、聊天用詞
i18n/         兩種語言的介面文字
src/coach/
  source/ perception/ filtering/ geometry/ features/    從影像到數字
  engine/       計數、架機檢查、處方、安全偵測、個人標準、經驗值
  app/          處理流程、一組訓練、引擎執行緒、聊天規則、比賽規則
  web/          FastAPI 頁面、課表、房間、手機、登入、雲端
  recording/ eval/ sim/ audio/ build/ kb/
tools/        Tunnel、部署、評測與診斷工具
tests/        自動測試                  docs/      索引見 docs/README.md
```

## 疑難排解

| 現象 | 處理 |
|---|---|
| `Errno 10048`，或改了卻沒有變 | 舊伺服器還佔著 8765。先關掉；這時看到的網頁是舊程式 |
| `WinError 4551` | 智慧型應用程式控制擋住新 `.venv` 裡的檔案。不要關掉它；改用原本能跑的環境，或執行 `bootstrap.ps1`。一律用 `uv run python -m …` 啟動 |
| `ModelMissingError` | 執行 `uv run python tools/fetch_models.py --variant full`，或修正 `COACH_MODELS_DIR` |
| 只有嗶聲，沒有語音 | 重新產生語音檔（見[快速開始](#快速開始)） |
| 首頁沒有 QR code | 先開伺服器，再開 Tunnel |
| 手機顯示 Forbidden | 要掃 QR code。直接打開 Tunnel 首頁本來就會被擋 |
| Google 顯示 `origin_mismatch` | 把實際網址加到 OAuth 用戶端，見 [DEPLOYMENT.md](docs/DEPLOYMENT.md#problems) |
| 每一下都是半程 | 再轉向側面一點，並讓全身入鏡 |

## 已知限制

- 只有開始計數前會檢查方向，之後轉身會讓次數比較不準。
- 側面看不準膝蓋內夾，所以側面深蹲時不會提醒。
- 最多四人同時，但真人只測過兩人。
- 手機鏡頭只有骨架、沒有影像，檢討時也不會有影片。
- 雲端版的提示要經過網路，可能比較慢。
- 這是課程專題，不是醫療器材。不舒服請立刻停止。

**下一步**：讓雲端房間由帳號（而不是筆電）擁有、收集更多人的標註錄檔、找出適合抬腿的鏡頭角度。

## 文件

技術報告：[提案](docs/report/01_提案說明書.md)、[方法](docs/report/02_方法說明書.md)、[版本差異](docs/report/03_版本差異_本機_Tunnel_Google.md)、[技術方法論](docs/report/04_技術方法論_十大重點.md)、[感知與量測](docs/report/05_感知與量測.md)、[可靠性與安全](docs/report/06_可靠性_安全與隱私.md)、[軟體架構](docs/report/07_軟體架構與可重現性.md)。

全部文件的索引在 [docs/README.md](docs/README.md)。建議先看[架構導覽](docs/ARCHITECTURE_TOUR.md)、[改碼演練](docs/CHANGE_DRILLS.md)、[部署](docs/DEPLOYMENT.md)與[更新紀錄](CHANGELOG.md)。

## 隱私與授權

- 在筆電上，錄檔只存在 `COACH_DATA_DIR`，不會提交到 Git。repo 裡沒有真人錄檔。
- 用手機鏡頭或雲端版時，只傳送關節點、次數與訓練紀錄。Google 登入只保存帳號的固定編號與顯示名稱，不保存 email 與大頭照。
- 課程期末專題，作者保留所有權利。
- 第三方套件：MediaPipe、OpenCV（Apache-2.0），FastAPI、pydantic、Jinja2（MIT／BSD），NumPy、SciPy（BSD），sounddevice（MIT），google-auth、requests（Apache-2.0）。語音檔用 edge-tts 產生，它是微軟服務的非官方用戶端，商業使用前必須更換。
