# 給您的回覆（第 2 版）：W1 修正 + W2

> 上一版：[`NEEDS_FROM_YOU.md`](NEEDS_FROM_YOU.md)（保留作歷史紀錄）。照著做的步驟在 [`runbook_w2.md`](runbook_w2.md)。

## 0. 先做這三件事（約 30 分鐘）

1. 解壓新版覆蓋 `D:\Projects\coach` → `Get-ChildItem -Recurse .\tools\setup\*.ps1 | Unblock-File`
2. `powershell -ExecutionPolicy Bypass -File .\tools\setup\diagnose_windows.ps1`（只讀）
3. 刪 `.venv` → `bootstrap.ps1 -PythonSource system` → **開新終端機** → `uv run python -m pytest -q` → `uv run python tools/camera_probe.py`

把 2、3 產生的檔案（`docs\devlog\env\diagnose_*.txt`、`camera_probe_*.json`、`camera_probe_*.png`）傳給我。

---

## 1. 我需要您提供／回覆的

### 🔴 W2 開始前

| # | 項目 | 為什麼 |
|---|---|---|
| 1 | `diagnose_*.txt` | 確認 SAC 狀態、哪些檔案被擋、相機是 MIPI 還是 USB、Frame Server 服務狀態 |
| 2 | `camera_probe_*.json` + `.png` | 哪個 index × API 讀得到畫面、是否全黑 |
| 3 | Windows「相機」App 能不能看到畫面（是/否） | 區分「驅動/硬體問題」與「我們的程式問題」 |
| 4 | `bootstrap -PythonSource system` 之後 `uv run python -m pytest -q` 的最後一行 | 確認 SAC 對策有效 |

若第 3 項是「否」：**不要花超過 30 分鐘救內建鏡頭**，直接用 USB webcam（規格見 `setup/06` §2.6）。
程式已經會自動備援（內建失敗 → 下一個 index），而 Demo 與錄資料本來就建議用三腳架上的 USB webcam。

### 🟠 W2 期間

| # | 項目 | 用途 |
|---|---|---|
| 5 | `num_poses` 2 vs 1 的 infer mean / p95（runbook_w2 §T2.6，按 `p`） | 決定「背景有人」檢查的代價是否可接受；W3 量端到端延遲時一起定案 |
| 6 | 助教的 GitHub 帳號（或您自己加，`setup/03` §3.1 有指令） | collaborator 以 Read 權限加入 |
| 7 | USB webcam 的型號（若購買／借用） | 我會把它的實際協商結果（MJPG、fps）寫進 `laptop_demo` profile 的預設 |
| 8 | `docs/devlog/w2_fit/fit_squat.json` + `.png`（自己 + 2 位同學） | 檢查標準與半程是否分得開；若重疊，W5 就要做個人化閾值 |
| 9 | 同學 5 分鐘測試的結果：左右手（舉左手 = 藍色 L）、`tools/view_check.py` 的 0/45/90（或 7 點）輸出 | W1 驗收的最後兩項，需要第二個人 |
| 10 | 您選的 3 段「黃金錄檔」名稱與正確次數（T2.8） | W5 自動化回歸測試的第一批資料 |

### 🟢 W3 開始前

| # | 項目 |
|---|---|
| 11 | 您的筆電設定裡有沒有 Windows Studio Effects（設定 → 藍牙與裝置 → 相機）；有的話確認自動取景已關 |
| 12 | W2 devlog（特別是 T2.4 的閾值理由） |

---

## 2. 您上次的回覆，我怎麼用的

| 您的回覆 | 我的處理 |
|---|---|
| Acer Nitro ANV16-A71，Ryzen AI 9 465，RTX 5070 Laptop 8 GB，D 槽 1.6 TB | 資料與快取全放 D 槽（不變）；Ryzen AI 的 NPU → 可能有 Studio Effects，已寫入文件；RTX 5070 留給 W8 |
| 內建鏡頭打不開；先試內建、不行換 USB、可以放棄內建 | `index: auto` + `api: auto`（MSMF → DSHOW）+ 全黑偵測 + `prefer_external` 開關 + `camera_probe` + `diagnose_windows.ps1`。內建能用就用，不能用自動換 |
| GPU 開發機 = Colab Pro，可 clone 私有 repo | `notebooks/01_colab_env_check.ipynb`：fine-grained read-only token 放 Colab Secrets；Colab 也當 T0.7 的「第二台機器」與跨機器重播驗證 |
| GitHub `JoeyHuang329`，repo `I2P_Final_Project`，助教看得到 | `setup/03` 更新指令、加 collaborator 指令、push 前檢查清單；錄檔與受試者資料一律在 repo 外 |
| 註解與文件以繁中為主，重要文件要英文版 | 英文：`README.md`（主）、`docs/en/setup_quickstart.md`、`docs/en/conventions.md`、`docs/en/recording_format.md`、`CHANGELOG.md`、程式中的使用者訊息與 log。繁中：註解、runbook、setup 細節、本檔、`README.zh-TW.md` |
| 維持 Python 3.11 | 不變；SAC 對策改用 python.org 的 3.11（`winget Python.Python.3.11`） |
| One Euro beta 4.0，W1 T1.3 用真實錄影再掃一次後定案 | 預設 4.0（defaults.yaml 有註解）；再掃方法見 runbook_w0_w1 T1.3。W2 起錄檔是原始未濾波資料，所以之後任何時候都能用 Replay 重掃 |
| 願意請同學做 5 分鐘左右/視角測試 | 列為上表第 9 項 |
| PowerShell 輸出（ssl、os error 4551、DSHOW） | 三個問題的根因與修正：§3.C、`setup/06` |

---

## 3. 我偏離計畫書／附錄的地方（請確認或駁回）

### A. 計畫書／附錄的錯誤，已修正（強烈建議接受）

| # | 出處 | 問題 | 修正 |
|---|---|---|---|
| 1 | 04 §8.1 FSM 範例 | `SETUP` 沒有任何轉移，永遠不會離開 | `SETUP → TOP`：訊號 ≥ `top_enter` 並停留 `min_dwell_s` |
| 2 | 同上 | 引用了未定義的 `t_rep_start`、`_reset_rep`、`hyst` | 以 `_Rep` 物件管理一下的狀態；遲滯由 `bottom_exit − bottom_enter` 明確定義 |
| 3 | 同上 | 違規集合從未清空：上一下（甚至開始前）的違規會污染下一下 | 只累積「這一下之內」的違規；`test_violation_before_rep_does_not_leak`、`…_into_next_rep` |
| 4 | 同上 | 離心時間 = 越過 `descend_enter` → 越過 `bottom_enter`：正常 2.5 秒一下只量到約 0.49 s，預設 `min_ecc_s=0.5` 會把**正常**動作判成 BOUNCING | 生理定義：離心 = 最後一次在頂端 → 最低點；pause = 最低點 +5° 內；向心 = 最低點 → 回到頂端 |
| 5 | T2.3 測試範例 | 訊號從 165° 直接開始往下、沒有站姿：在正確的 FSM（需先看到站姿）上一定失敗 | 4 個測試全保留，前面加 0.5 秒站姿；另補 16 個 |
| 6 | 附錄 B §10 Recorder | `self.q.put(("event", e))` 會阻塞主迴圈 | `put_nowait`；佇列滿時事件暫存、收尾補寫（**不丟**）；影格丟棄則計數 |
| 7 | 同上 | `_pack` 未定義；fps 寫死 30；npz 與 mp4 無法對齊 | `_pack` 實作、固定形狀；用來源實際 fps；每列記 `video_idx`（−1 = 未寫入） |
| 8 | 同上 | `meta.json` 只在開始或結束寫一次：崩潰時分不出錄檔是否完整 | 開始寫 `status: recording`，結束原子性覆寫 `complete` |

### B. 設計取捨（合理但可討論）

| # | 改動 | 理由 |
|---|---|---|
| 9 | FSM 閾值放 `config/defaults.yaml → engine.fsm`，**不放**知識庫 | 它們是量測系統的參數（T2.4 擬合、可個人化覆寫），不是運動科學知識。W6 寫知識庫時附錄 A 的 `rom_gate` 直接引用，不要寫兩份 |
| 10 | T2.4 的標籤在**錄的時候**給（`--condition normal / half / pattern:FFHFFH…`） | 不需事後逐下標註；標籤是「被指示做什麼」而非「引擎判了什麼」，避免 T5.8 的循環論證 |
| 11 | 最小 Replay 從 W5 提前到 W2（新增 T2.8） | T2.4 擬合需要重播；每次改參數都需要「舊錄檔有沒有被改壞」的答案 |
| 12 | `num_poses: 2` + 主角追蹤（離上一幀髖中心最近者，否則面積最大者） | 「背景無他人」若只偵測 1 人根本判不出來；且背景有人時 MediaPipe 可能跳到別人身上。代價待您量（§1 第 5 項） |
| 13 | 架機檢核每項為 pass / fail / **unknown**；unknown 不擋放行但會顯示 | 例：伏地挺身預備姿勢量不到翻滾角、蹲著時不估水平。不顯示「沒看」會讓使用者以為系統檢查過了 |
| 14 | 上一版的 ⑫「放行時凍結視角」已實作 | `SetSession.can_diagnose()` 一律用凍結值；即時 φ 只用來提示 |
| 15 | 錄檔存**原始**（未濾波）姿態 | 重播時濾波、特徵、FSM 全部用當下的 config 重算——這樣 beta 等參數才能事後重掃 |
| 16 | RIR／組末衰退／備註在結束時於**終端機**詢問 | W2 沒有 UI 表單；W3 語音、W5 流程再改。事後補寫會被標 `rir_entered_late` |
| 17 | 計數期間架機檢核仍在背景跑，只顯示不擋 | 鏡頭被碰歪時使用者看得到；但不中斷正在進行的一組 |

### C. W1 修正（您的筆電實測）

| 問題 | 根因 | 修正 |
|---|---|---|
| `unknown url type: https` | Smart App Control 擋 uv 下載的 Python 的 `_ssl.pyd`（無簽章） | python.org 的 Python 3.11 + `UV_PYTHON_PREFERENCE=only-system`；`fetch_models.py` 備援 `curl.exe` |
| `pytest` os error 4551 | uv 產生的 `.venv\Scripts\*.exe` 啟動器無簽章 | 全專案（文件、CI、bootstrap）改 `uv run python -m …` |
| DSHOW 打不開內建鏡頭 | MIPI 鏡頭只走 Media Foundation | `api: auto`（MSMF → DSHOW）、`index: auto`、全黑偵測、`OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` |
| 版本 | — | 0.1.0 → **0.2.0**；`app_version` 帶 git sha 寫入每個錄檔 |

---

## 4. 上一版「W2 以後的問題」五項的狀態

| # | 問題 | 狀態 |
|---|---|---|
| 1 | `FineBackend` 介面兩份文件不一致 | **未動**（W8）。W8 以附錄 C 為準：`infer()`/`infer_session()` 皆有預設 + `mode` 屬性 |
| 2 | `ingest_offline.py` 用浮點 `source_ts` 當 key | **已在資料層解決**：錄檔每列有整數 `frame_idx` 與 `video_idx`，W8 一律以整數索引對齊（`docs/en/recording_format.md`） |
| 3 | T1.6 只驗 0/45/90 | **已完成**（`view_check.py` 預設 7 點）；還差同學協助的實機那一次（§1 第 9 項） |
| 4 | Recorder `put` 會阻塞 | **已修正**（§3.A 第 6 項）並有測試（`test_full_queue_never_blocks_and_never_loses_events`） |
| 5 | `squat_heel_elevated` 的 `axis: incline` | **仍待 W6 前討論**，並新增一個發現：W2 的 `heel_lift` 特徵（SQ_HEEL 的訊號）在「腳跟墊高」變化下**整組都是正值**。W4 的 SQ_HEEL 偵測器必須用「相對該組站姿基準的變化量」，不能用絕對值，否則選了墊高變化的使用者每一下都會被判腳跟離地 |

---

## 5. 我沒能驗證的部分（請您在實機補上）

我的環境是 Linux、沒有相機、沒有 Windows。以下只有您能驗：

| 項目 | 我做了什麼 | 您要確認什麼 |
|---|---|---|
| SAC 對策 | 依錯誤訊息與 SAC 的已知行為推斷；`.ps1` 以 PowerShell 7 做過語法解析 | bootstrap 在 Windows PowerShell 5.1 跑完、pytest 全綠 |
| MSMF 開啟內建鏡頭 | 以假的 VideoCapture 測完所有分支（`tests/test_camera_open.py`） | `camera_probe` 實際結果 |
| `num_poses: 2` 的延遲 | — | §1 第 5 項 |
| 真人訊號的閾值 | 合成資料：標準 ~75°、半程 ~133°，間隔 51° | 真人的分布（§1 第 8 項）——合成資料一定分得開，真人不一定 |
| `video.mp4`（`mp4v` 編碼）在 Windows 上播放 | Linux 上寫入與讀回成功 | 用「媒體播放器」或 VLC 打開一段；打不開告訴我，改 `recording.video_fourcc` |
| 架機檢核的門檻（光線 45、距離 0.45–0.85、水平 8°） | 合成資料上的行為正確 | 實機：正常室內光線、正常距離時應全部通過；若常誤擋，把畫面上的數值告訴我 |

---

## 6. 兩項新增任務（W2）

- **T2.8 Replay-first 回歸測試**：最小 Replay 提前到 W2；每次改 FSM 參數或特徵，重播 3 段黃金錄檔；Colab 驗跨機器一致。
- **T2.9 錄製協定與資料衛生**：代號、錄時標籤、當下填 RIR、錄檔不進 Git/不上雲、每週備份、`status` 不完整者排除。
  理由：資料從本週開始累積，而 repo 助教看得到；W5 的正式評測資料會沿用這裡的習慣。

細節：`runbook_w2.md` §4。

---

## 7. 一段給您的話

W1 在您筆電上踩到的兩個坑（Smart App Control、MIPI 鏡頭）都不是程式邏輯的錯，而是「開發環境與執行環境不同」——
這正是計畫書把 `laptop_demo` 每週驗證列為紀律的原因，也是報告裡很好的一段工程論述：
**CI 在 Linux 與 Windows runner 上全綠，但真實的學生筆電有 runner 沒有的安全政策與相機堆疊。**
請把這兩個問題的症狀、根因、對策寫進 devlog；第 10 週的報告「部署與可靠性」一節就有了第一手材料。
