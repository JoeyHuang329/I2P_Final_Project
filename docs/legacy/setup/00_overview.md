# 環境建置總覽（Windows 原生 + PowerShell + uv）

> 三個前提，全部來自您的指示：**不用 conda（改 uv）**、**不用 WSL（改 PowerShell）**、Demo 固定跑筆電。
> 第一次照這份從上做到下約 45–60 分鐘（大部分是下載）。之後每天只需要 `uv run ...`。

## 順序

| # | 文件 | 做什麼 | 時間 |
|---|---|---|---|
| 1 | [01_windows_powershell.md](01_windows_powershell.md) | PowerShell 執行原則、winget 裝工具、環境變數、相機/麥克風權限、電源 | 15 min |
| 2 | [02_uv.md](02_uv.md) | uv 是什麼、建 .venv、日常指令、加套件、W8 的 CUDA 輪子 | 10 min |
| 3 | [03_git_github.md](03_git_github.md) | Git 設定、換行、SSH、GitHub repo、分支與 commit 規範、備份 | 15 min |
| 4 | [04_docker.md](04_docker.md) | **結論：W0–W1 不使用 Docker**，以及理由與未來何時考慮 | 3 min 閱讀 |
| 5 | [05_colab.md](05_colab.md) | Colab Pro + Google Drive 資料路徑（T0.5）；Colab 當第二台機器 | 15 min |
| 6 | [06_windows_troubleshooting.md](06_windows_troubleshooting.md) | ★ W1 實測問題：Smart App Control、SSL、相機打不開 | 遇到再看 |
| 7 | [07_audio_tts.md](07_audio_tts.md) | W3：輸出裝置、WASAPI、語音合成（sapi / edge / Kokoro）、`--flash` | 20 min |

懶人路徑：做完 1 的「執行原則」一步之後，直接跑

```powershell
cd D:\Projects\coach      # 您的 repo 位置（資料仍放 D:\proj\data 等）
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1
```

它會做完 1–3 中能自動化的部分（winget、環境變數、git 全域設定、uv、模型、測試、環境報告）。
**跑完請開一個新的終端機**，新的使用者環境變數才會生效。

## 需要初始化／設定的東西一覽

| 項目 | 一句話說明 | 誰來做 |
|---|---|---|
| PowerShell 執行原則 `RemoteSigned`（CurrentUser） | 允許執行本機 .ps1 | 您（一次） |
| winget：Git、uv、VC++ 執行階段 | 版本控制、Python 管理、mediapipe/opencv 的 DLL 依賴 | bootstrap |
| winget：Python 3.11（python.org） | Smart App Control 開著時，uv 下載的 Python 會被擋 | bootstrap（SAC 開時自動） |
| `UV_PYTHON_PREFERENCE=only-system` | 只用有簽章的系統 Python | bootstrap |
| `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` | MSMF 開相機加速（MIPI 內建鏡頭只走 MSMF） | bootstrap + 程式內 |
| Windows Studio Effects「自動取景」= 關 | 會裁切/縮放畫面，破壞幾何（距離、視角） | 您（一次） |
| 使用者環境變數 `UV_CACHE_DIR`、`UV_PYTHON_INSTALL_DIR` | uv 快取與 Python 放 D 槽，不塞 C 槽 | bootstrap |
| 使用者環境變數 `COACH_DATA_DIR`、`COACH_MODELS_DIR` | 錄影與模型放 D 槽、在 repo 外 | bootstrap |
| `PYTHONUTF8=1` | Python 讀寫檔案預設 UTF-8（中文 YAML、devlog） | bootstrap |
| `git config --global core.longpaths true` 等 | 長路徑、換行交給 `.gitattributes` | bootstrap |
| `git config --global user.name / user.email` | commit 作者 | 您（一次） |
| SSH key + GitHub | push 到私有 repo | 您（一次） |
| Windows「相機」「麥克風」隱私權限 | 桌面應用程式可存取，否則 OpenCV 只會讀到黑畫面 | 您（一次） |
| 電源模式「最佳效能」+ 插電 | 避免降頻讓 FPS 悄悄掉一半 | 您（每次量測前） |
| Defender 排除 `D:\proj` | 避免掃描 .venv 拖慢 uv 與匯入（選用） | 您（一次，需管理員） |
| MediaPipe 模型 + SHA-256 lock | MediaPipe 1.x 只剩 Tasks API，需要外部 .task 檔 | bootstrap / `tools/fetch_models.py` |
| Colab：Drive 授權、GPU 執行階段 | T0.5 | 您 |
| rclone（選用） | 可腳本化的 筆電 → Drive 上傳，W8 會用 | 您（選用） |

## 建議的資料夾佈局

```
D:\proj\
├─ coach\            ← 這個 repo（git clone 到這裡；不要放在 OneDrive 底下）
├─ data\             ← COACH_DATA_DIR：clips、calib、screens、bench、之後的 sessions
├─ models\           ← COACH_MODELS_DIR：*.task（lock 檔仍在 repo 的 models/）
├─ python\           ← UV_PYTHON_INSTALL_DIR
└─ cache\uv\         ← UV_CACHE_DIR
```
