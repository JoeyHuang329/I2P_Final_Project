# 06 · Windows 疑難排解（W1 在您筆電上實測到的問題）

> 英文摘要：[`docs/en/setup_quickstart.md`](../en/setup_quickstart.md#troubleshooting)
>
> 先跑一次診斷（只讀取，不改任何設定），把輸出檔傳給我：
>
> ```powershell
> cd D:\Projects\coach
> powershell -ExecutionPolicy Bypass -File .\tools\setup\diagnose_windows.ps1
> # → docs\devlog\env\diagnose_<主機>_<時間>.txt
> ```

| 症狀 | 原因 | 一行解法 | 細節 |
|---|---|---|---|
| `URLError: unknown url type: https` | uv 下載的 Python 的 `_ssl` 被 Smart App Control 擋 | bootstrap `-PythonSource system` | §1 |
| `Failed to spawn: pytest … (os error 4551)` | `.venv\Scripts\pytest.exe` 啟動器沒有簽章 | `uv run python -m pytest` | §1 |
| `DSHOW: can't be used to capture by index` | 內建 MIPI 鏡頭只走 Media Foundation | 預設 `api: auto` 已處理（MSMF 優先） | §2 |
| 相機開得起來但全黑 | 實體遮蓋、快捷鍵、隱私權 | 看 `camera_probe` 的 `black_frames` | §2.3 |
| 開相機要等 10–20 秒 | MSMF 硬體轉換初始化 | `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0`（已設） | §2.4 |
| 畫面會自己縮放/跟著人跑 | Windows Studio Effects 自動取景 | 關掉自動取景 | §2.5 |

---

## 1. Smart App Control（SAC）

### 1.1 發生了什麼

Windows 11 的 SAC 只允許「有可信簽章」或「雲端信譽良好」的執行檔與 DLL。在您的機器上：

| 檔案 | 誰產生的 | 有簽章？ | 結果 |
|---|---|---|---|
| `D:\proj\python\cpython-3.11-…\python.exe` 與 `DLLs\_ssl.pyd`、`libssl-3-x64.dll` | uv 下載（python-build-standalone） | 否 | `import ssl` 失敗 → urllib 不認得 https |
| `.venv\Scripts\pytest.exe`、`coach.exe` | uv 建 venv 時產生的「trampoline」啟動器 | 否 | os error 4551 |
| python.org 的 `python.exe`、`_ssl.pyd` | Python Software Foundation | **是** | 正常 |
| `C:\Windows\System32\curl.exe` | Microsoft | **是** | 正常 |

### 1.2 檢查 SAC 狀態

```powershell
(Get-MpComputerStatus).SmartAppControlState          # On / Off / Eval
# 或看登錄機碼：0 = Off、1 = On、2 = Evaluation
Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy" -Name VerifiedAndReputablePolicyState
# 最近 24 小時被擋的檔案（事件 3033/3034/3076/3077）
Get-WinEvent -LogName "Microsoft-Windows-CodeIntegrity/Operational" -MaxEvents 50 |
  Where-Object { $_.Id -in 3033,3034,3076,3077 } | Select-Object TimeCreated, Id, Message -First 10
```

### 1.3 解法（bootstrap v2 已自動化）

```powershell
cd D:\Projects\coach
Remove-Item -Recurse -Force .venv                         # 舊的 .venv 是用 uv 下載的 Python 建的
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1 -PythonSource system
# 開新終端機後：
uv run python -c "import ssl, sys; print(sys.executable, ssl.OPENSSL_VERSION)"
uv run python -m pytest -q
```

`-PythonSource system` 會：`winget install Python.Python.3.11` → 設使用者環境變數
`UV_PYTHON_PREFERENCE=only-system` → 用 python.org 的 Python 重建 `.venv`。
`-PythonSource auto`（預設）偵測到 SAC 為 On/Eval/無法判斷時也會走這條路。

**之後所有指令一律 `uv run python -m …`**：

| 不要 | 要 |
|---|---|
| `uv run pytest` | `uv run python -m pytest` |
| `uv run coach` | `uv run python -m coach` |
| `uv run ruff check …` | `uv run python -m ruff check …` |
| `uv run python tools\x.py` | 不變（本來就是 python.exe） |

### 1.4 為什麼不建議關掉 SAC

在多數 Windows 11 版本上，SAC 一旦關閉就**無法再打開**（除非重設/重灌系統）。它擋的是真正的惡意軟體，
而我們的問題有乾淨的替代方案。若某天真的需要關（例如 W8 某個 GPU 工具鏈沒有簽章），請先問我，
通常改在 Colab 跑即可。

### 1.5 模型下載的備援

`tools/fetch_models.py` 先試 Python 的 urllib；ssl 不可用或失敗時自動改用 `curl.exe -fL --retry 3`，
下載完一樣驗 SHA-256。兩者都失敗時，手動用瀏覽器下載 `models/models.lock.json` 裡的 URL，
放到 `$env:COACH_MODELS_DIR`，再跑一次 `fetch_models.py`（它只會驗證雜湊）。

---

## 2. 相機

### 2.0 W3 更新：您的鏡頭實際上是什麼

2026-10-25 的診斷顯示，您的內建鏡頭是 **ACER FHD User Facing（USB 介面，VID_0408）**，另有一顆 Windows Hello 用的
IR 鏡頭；不是先前推測的 MIPI 鏡頭。目前 MSMF 與 DSHOW 都打得開 index 0（MSMF 約 0.6–0.9 s、DSHOW 約 3 s），
所以 `laptop_demo.yaml` 已寫死 `index: 0, api: msmf`。上週打不開的原因無法事後確定；最常見的是
**其他程式占用鏡頭**——診斷當下 Microsoft Teams 正在執行，Teams 在背景也可能占用鏡頭。開 coach 前請完全結束 Teams。
下面 §2.1 的 MIPI 說明對其他機型仍成立，保留作參考。

### 2.1 為什麼 DSHOW 打不開某些筆電的內建鏡頭

AMD Ryzen AI / Intel Core Ultra 世代的筆電內建鏡頭多半是 **MIPI** 鏡頭，經由 Windows 的
「Camera Frame Server」以 **Media Foundation（MSMF）** 提供，DirectShow 看不到它。
USB webcam（UVC）通常兩種 API 都看得到。

`config/defaults.yaml` 的 `source.camera`：

```yaml
index: auto          # 從 0 往上試，第一個「真的讀得到非全黑畫面」的勝
api: auto            # Windows 上依序試 msmf → dshow
prefer_external: false
fourcc: MJPG         # 讀不到畫面時自動退回預設格式
```

### 2.2 一步一步排查

```powershell
# 1) 先確認 Windows 自己能不能用：開「相機」App。看不到畫面 → 不是我們的問題，先修驅動/權限
start microsoft.windows.camera:

# 2) 列出相機裝置：InstanceId 以 USB\ 開頭 = USB webcam；其他（如 ACPI\、SWD\）= 內建 MIPI
Get-PnpDevice -Class Camera, Image -PresentOnly | Format-Table Status, FriendlyName, InstanceId -AutoSize

# 3) Camera Frame Server 服務（MSMF 需要；Disabled 的話 MIPI 鏡頭一定打不開）
Get-Service FrameServer, FrameServerMonitor | Format-Table Name, Status, StartType

# 4) 逐一試 index × API，並存縮圖
uv run python tools/camera_probe.py
# → docs\devlog\env\camera_probe_<時間>.json / .png，最後一行 "auto would pick ..."

# 5) 冒煙測試（會用跟 coach 相同的開啟邏輯）
uv run python tools/smoke_test.py                       # 自動
uv run python tools/smoke_test.py --api msmf --index 0  # 指定
```

### 2.3 權限與實體開關

- 設定 → 隱私權與安全性 → 相機：「相機存取」開、「讓應用程式存取您的相機」開、
  **「讓桌面應用程式存取您的相機」開**（Python 屬於桌面應用程式）
- 實體遮蓋片／鍵盤上的相機快捷鍵（有些機種是 Fn + 某個 F 鍵）：`camera_probe` 會回報 `black_frames`
- 同一顆相機一次只能給一個程式：關掉 Teams、LINE、Discord、OBS、瀏覽器分頁

### 2.4 MSMF 開啟很慢

已知的 OpenCV 行為：MSMF 會先初始化硬體轉換，常要 10–20 秒。
`OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` 可縮到 1–2 秒，但**必須在 `import cv2` 之前**設定。
我們在三個地方設：bootstrap（使用者環境變數）、`coach/__init__.py`、`tools/smoke_test.py` 開頭。

### 2.5 Windows Studio Effects：關掉「自動取景」

Ryzen AI 筆電有 NPU，通常會有 Windows Studio Effects。設定 → 藍牙與裝置 → 相機 → 選內建相機：

| 效果 | 對我們的影響 | 設定 |
|---|---|---|
| **自動取景（Automatic framing）** | 畫面會裁切、縮放並跟著人移動 → 距離檢查、視角估計、校準全部失效 | **關** |
| 背景效果（模糊） | 可能讓四肢邊緣糊掉 | 關 |
| 眼神接觸 | 只影響臉部 | 無所謂 |

USB webcam 不受 Studio Effects 影響（它只套用在支援的內建鏡頭）。

### 2.6 如果內建鏡頭救不回來：改用 USB webcam（建議 Demo 本來就用）

即使內建鏡頭修好，**Demo 與錄資料仍建議用三腳架上的 USB webcam**：內建鏡頭的高度、角度跟著螢幕走，
側面 90°、正面 0° 的架設很難重現，而且使用者要遠離筆電 2.5–3.5 m。

| 規格 | 建議 | 理由 |
|---|---|---|
| 介面 | UVC（免驅動）、USB-A 或 USB-C | Windows 原生支援，DSHOW / MSMF 都看得到 |
| 解析度/幀率 | 1080p30 且支援 **MJPG**；能 720p60 更好 | 我們用 720p；W3 量完延遲才決定要不要 60 fps |
| 視角（FOV） | 約 78–90° | 太窄要退很遠才全身入鏡；太廣邊緣變形 |
| 對焦 | 定焦或穩定的自動對焦 | 人前後移動時不要一直拉焦 |
| 固定 | 底部有 1/4" 螺孔 + 小三腳架（約 1 m 高） | 架機檢核的「相機水平」才有意義 |

常見的 Logitech C920/C922 等級即可。插上之後：

```powershell
uv run python tools/camera_probe.py                                   # 看 USB 是第幾號
uv run python -m coach --set source.camera.prefer_external=true       # USB 優先（從高 index 往下掃）
uv run python -m coach --set source.camera.index=1                    # 或直接指定
```

### 2.7 備援設計（程式怎麼做）

1. `index: auto` 從 0 掃到 `max_index-1`，每個 index 依序試 MSMF → DSHOW
2. 每次嘗試要在 `warmup_s` 內**真的讀到影格**，且不是全黑，才算成功（打開了但全黑不算）
3. MJPG 讀不到畫面就退回相機預設格式再試一次
4. 全部失敗 → `CameraOpenError`，列出每一次嘗試與原因，並給提示
5. 成功的組合寫進錄檔的 `meta.json → source.camera`，事後知道當時用的是哪顆鏡頭

---

## 3. 其他

| 症狀 | 解法 |
|---|---|
| `.ps1` 中文註解變亂碼、或解析錯誤 | 檔案需 UTF-8 **with BOM** + CRLF（repo 的 `.gitattributes`/`.editorconfig` 已設定）；不要用記事本另存成 UTF-8 無 BOM |
| `無法載入檔案 …ps1，因為這個系統上已停用指令碼執行` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`，或用 `powershell -ExecutionPolicy Bypass -File …` |
| 從 zip 解壓的 .ps1 被擋 | `Get-ChildItem -Recurse .\tools\setup\*.ps1 \| Unblock-File` |
| `uv sync` 很慢 | Defender 排除 `D:\proj` 與 `D:\Projects`（01 §6） |
| 中文 YAML 讀出亂碼 | 確認 `PYTHONUTF8=1`（新終端機才生效） |
| `num_poses: 2` 之後 FPS 掉很多 | W3 起預設已是 1；要改 2 前先 `uv run python tools/bench_infer.py --session <錄檔>` 量代價 |
| CodeIntegrity 記錄擋了 McAfee 的 DLL | 與本專案無關（McAfee 自己的外掛未通過 SAC）；若 McAfee 運作異常請更新或洽廠商 |
| 沒聲音 / 聲音延遲很大 | `docs/setup/07_audio_tts.md`；**不要用藍牙耳機量延遲**（藍牙多 150–250 ms） |
