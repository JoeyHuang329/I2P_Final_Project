# 01 · Windows 與 PowerShell 初始化

> 全部在 **Windows 原生**完成，不需要 WSL。指令以 Windows PowerShell 5.1 或 PowerShell 7 皆可。
> 需要「系統管理員」的步驟有標 🛡；其餘用一般使用者即可。

## 0. ★ 先看這裡：Smart App Control（W1 實測發現）

您的筆電（Windows 11 26200）實測出現：

```
urllib.error.URLError: <urlopen error unknown url type: https>          ← fetch_models
error: Failed to spawn: `pytest`  Caused by: 應用程式控制原則已封鎖此檔案。 (os error 4551)
```

兩者同一個原因：**Smart App Control（SAC）** 封鎖沒有數位簽章的執行檔。
uv 下載的 Python（python-build-standalone）的 `_ssl.pyd` 與 uv 產生的 `pytest.exe`/`coach.exe` 小啟動器都沒有簽章。

**對策（bootstrap v2 已自動化）**：

1. 用 python.org 的 Python 3.11（有 PSF 簽章）：`winget install Python.Python.3.11`，並設 `UV_PYTHON_PREFERENCE=only-system`
2. 永遠用 `uv run python -m pytest`、`uv run python -m coach`（走已簽章的 `python.exe`，不走啟動器）
3. 下載失敗時 `fetch_models.py` 會自動改用 Windows 內建、有簽章的 `curl.exe`

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1 -PythonSource system
```

**不建議關掉 SAC**：在多數版本上關掉後就無法再開回來（除非重灌）。細節與檢查方法：[06_windows_troubleshooting.md](06_windows_troubleshooting.md)。

## 1. 執行原則（一次）

Windows 預設不允許執行 `.ps1`。只對自己的帳號開放「本機腳本可執行、網路下載的需簽章」：

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
Get-ExecutionPolicy -List          # CurrentUser 應為 RemoteSigned
```

> 從 zip 解壓出來的 `.ps1` 可能被標記為「來自網際網路」，執行前解除封鎖：
> `Get-ChildItem -Recurse D:\proj\coach\tools\setup\*.ps1 | Unblock-File`

## 2. 安裝工具（winget）

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
winget install --id Microsoft.VCRedist.2015+.x64 -e     # mediapipe / opencv 的 .pyd 需要
winget install --id Python.Python.3.11 -e               # ★ W1 修正：Smart App Control 開著時必裝（見下方）
# 選用
winget install --id GitHub.cli -e                       # gh：建 repo、看 CI
winget install --id Rclone.Rclone -e                    # T0.5 / W8 的 Drive 上傳
winget install --id Microsoft.VisualStudioCode -e
```

裝完**關掉並重開終端機**（PATH 才會更新），確認：

```powershell
git --version ; uv --version
```

> 沒有 winget？從 Microsoft Store 安裝「App Installer」。或 uv 用官方安裝腳本：
> `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

## 3. 使用者環境變數（把重的東西放 D 槽）

```powershell
$Root = "D:\proj"
[Environment]::SetEnvironmentVariable("UV_CACHE_DIR",          "$Root\cache\uv", "User")
[Environment]::SetEnvironmentVariable("UV_PYTHON_INSTALL_DIR", "$Root\python",   "User")
[Environment]::SetEnvironmentVariable("UV_LINK_MODE",          "copy",           "User")
[Environment]::SetEnvironmentVariable("COACH_DATA_DIR",        "$Root\data",     "User")
[Environment]::SetEnvironmentVariable("COACH_MODELS_DIR",      "$Root\models",   "User")
[Environment]::SetEnvironmentVariable("PYTHONUTF8",            "1",              "User")
```

| 變數 | 為什麼 |
|---|---|
| `UV_CACHE_DIR` | uv 的 wheel 快取會長到數 GB（W8 的 torch 更大），不要放 C 槽 |
| `UV_PYTHON_INSTALL_DIR` | uv 自己下載的 Python 放這裡（**Smart App Control 開著時不用它**，見下方） |
| `UV_PYTHON_PREFERENCE=only-system` | ★ W1 修正：只用 python.org 安裝的（有簽章的）Python，不用 uv 下載的 |
| `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` | ★ W1 修正：MSMF 開相機從 10–20 秒縮到 1–2 秒（程式內也會設，雙保險） |
| `UV_LINK_MODE=copy` | 快取（D 槽）與 .venv 若在不同磁碟，hardlink 會失敗並警告；直接複製 |
| `COACH_DATA_DIR` | 錄影、校準、截圖。**在 repo 外**，所以永遠不會被誤 commit |
| `COACH_MODELS_DIR` | `.task` 模型檔。lock 檔（SHA-256）仍在 repo 的 `models/` |
| `PYTHONUTF8=1` | 中文 YAML / devlog 讀寫不會因系統預設 cp950 而亂碼 |

> 計畫書中的 `OLLAMA_MODELS`、`HF_HOME` 等 W7–W8 才需要，屆時再設，不預先佔位。

## 4. 相機與麥克風權限（一次）

設定 → 隱私權與安全性 → **相機**：「讓桌面應用程式存取您的相機」= 開。**麥克風**同理（`tools/audio_latency.py` 需要）。
沒開的症狀：OpenCV 能 `open` 但讀到全黑畫面，或 `cap.read()` 一直失敗。

另外：**關掉其他會占用相機的程式**（Teams、LINE、OBS、瀏覽器分頁）。Windows 上同一顆相機一次只能被一個程式用。

## 5. 電源與效能（每次量測前）

- 插電；設定 → 系統 → 電源 → 電源模式：**最佳效能**
- NVIDIA 控制台 → 管理 3D 設定 → 程式設定：把 `D:\proj\coach\.venv\Scripts\python.exe` 設為「高效能 NVIDIA 處理器」（W8 起才有差，W1 的 MediaPipe 跑 CPU）
- 筆電散熱：量延遲（T3.6）時墊高散熱。降頻會讓 FPS 從 30 悄悄掉到 15（計畫 T9.9）

## 6. Defender 排除（選用，🛡）

```powershell
Add-MpPreference -ExclusionPath "D:\proj"
```
效果：`uv sync` 與第一次 `import mediapipe` 明顯變快。若是學校/公司電腦有管理政策，請略過。

## 7. 終端機建議

- 用 **Windows Terminal** + PowerShell 7（`winget install Microsoft.PowerShell`）。5.1 也能跑，但 7 的 UTF-8 預設與錯誤訊息比較友善。
- 不要在 OneDrive 同步資料夾裡放 repo：OneDrive 會鎖住 `.venv` 檔案，`uv sync` 會隨機失敗。
- 路徑含中文或空白也能用，但能避免就避免（某些 C 擴充套件的錯誤訊息會很難讀）。

## 8. 一個常見陷阱：兩個 OpenCV

`mediapipe` 依賴 `opencv-contrib-python`。若之後有人 `uv add opencv-python`，兩者會互相覆蓋 `cv2`，
症狀是「某些函式突然不見」或 `cv2.imshow` 失效。`tools/env_report.py` 與 `bootstrap.ps1` 會檢查並警告。
修法：`uv remove opencv-python`。
