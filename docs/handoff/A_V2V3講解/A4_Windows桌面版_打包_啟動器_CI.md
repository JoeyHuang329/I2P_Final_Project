# A4 · Windows 桌面版、打包、啟動器、CI（V2 → V3）

> 對應檔案：`src/coach/desktop.py`、`packaging/*`、`Build_Windows.bat`、`Build_Installer.bat`、`Launch_Coach.bat`、`Launch_Coach_Auto.bat`、`installer/BodyweightCoach_V3_Setup.exe`（Git LFS）、`.github/workflows/{ci,windows-package}.yml`、`src/coach/core/{paths,version}.py`
> 作者附的說明：`WINDOWS_APP.md`、`START_HERE.md`、`PACKING_REPORT.md`、`PUSH_GUIDE.md`

---

## 1. 共同核心：`coach.desktop`

**本質：把現有的 FastAPI 網頁介面包進一個 Edge WebView2 視窗**——引擎、模板、JS 完全沿用，沒有另寫一套 UI。

流程（`run_desktop()`）：
1. `configure_runtime()`：資料夾預設 `%LOCALAPPDATA%\BodyweightCoach\data`（可用 `COACH_DATA_DIR` 覆寫）；打包版強制用內附模型；把內附的語音 WAV「只補不蓋」複製到資料夾。
2. 打包版沒有 console → stdout/stderr 導到 `coach.log`。
3. `EngineService(cli=["run.lang=en"])` + `i18n.set_lang("en")`：**預設英文**（UI 上的語言切換照樣能用）。
4. 綁定 `127.0.0.1:0`（隨機 port）；`TrustedHostMiddleware` 只允許 127.0.0.1；另加中介層：Origin 不同或 `sec-fetch-site: cross-site` 一律 403（保護本機的鏡頭/控制 API 不被別的網頁呼叫）。
5. uvicorn 在背景執行緒啟動，最多等 20 秒。
6. `--smoke-test`：不開視窗、不開鏡頭，打 6 個路由檢查標記字串（首頁的 `ai-setup`、Boss 戰頁、insights、battle.js、planner、planner.js）＋ `/api/status` 為 idle，回傳 0。
7. 否則 `webview.create_window("Bodyweight Coach V3", …)`，`private_mode=True`。
8. 關窗 → `svc.stop()` → 停 server → 關 socket。
9. 啟動失敗 → 寫 `coach-startup-error.log`，Windows 上跳 MessageBox。

`core/paths.py`：打包時 `REPO_ROOT = sys._MEIPASS`。`core/version.py`：打包或沒有 `.git` 時版本只回 `__version__`（不呼叫 git）。

⚠ **原始碼模式執行 `python -m coach.desktop` 需要 `pywebview`，但它不在 `pyproject.toml` 的依賴裡**（只在打包腳本裡另外安裝）。CI 的 `--smoke-test` 在 import webview 之前就結束，所以 CI 測不到這件事。要在原始碼模式開視窗：`uv pip install "pywebview>=5.4,<7"`，或直接用瀏覽器版 `python -m coach.web`。

## 2. 三種啟動方式

| 方式 | 檔案 | 適合 | 說明 |
|---|---|---|---|
| 瀏覽器版（簡易） | `Launch_Coach.bat` | 已經 `uv sync` 過 | 找 uv → `uv run python -m coach.web --lang en` |
| 瀏覽器版（全自動） | `Launch_Coach_Auto.bat`（V3 重寫，164 行） | 新電腦、評審 | ① 找 uv（PATH、`~\.local\bin`、WinGet 路徑…），找不到就**詢問後**用 WinGet 安裝 ② `uv sync --locked --python 3.11 --no-dev --inexact`（先試 `--offline`）③ `fetch_models.py --variant full --verify`，失敗才下載 ④ 啟動 `coach.web --lang en` |
| 桌面版 | 安裝 `BodyweightCoach_V3_Setup.exe` | 不想碰終端機的人 | 見 §4 |

三者都**用 uv、不用 conda**，符合您的限制。

## 3. V2 的打包路線：PyInstaller + Inno Setup

`Build_Windows.bat`（`--ci` 參數給 GitHub Actions 用）：
1. 用**獨立的** `.venv-build`（`UV_PROJECT_ENVIRONMENT`），不動您的 `.venv`
2. `uv sync --locked --python 3.11 --no-dev`，再 `uv pip install pyinstaller pywebview`
3. 下載並驗證**所有**模型（`--variant all`）
4. `PyInstaller packaging\BodyweightCoach.spec`（把 config、catalog、i18n、knowledge、assets、models、模板、靜態檔、語音快取打包；收集 mediapipe、pywebview、pythonnet 等）
5. 跑打包後的 `--smoke-test`
6. 產生 `release\BodyweightCoach_Portable.zip`；裝了 Inno Setup 6 就順便做 `release\BodyweightCoach_Setup.exe`（`packaging/BodyweightCoach.iss`）

GitHub Actions：`windows-package.yml`（手動觸發 `workflow_dispatch`）在 `windows-latest` 跑 `Build_Windows.bat --ci`，上傳 portable ZIP（V3 另外嘗試上傳安裝檔）。作者註明：**手動 build workflow 未測過**。

## 4. V3 的打包路線：內嵌 Python runtime + C 啟動器 + NSIS

這是實際 commit 進 repo 的安裝檔所用的路線（`WINDOWS_APP.md`「Developer builds」）：

1. 準備 Windows x64 standalone CPython 3.11.18 到 `win/runtime/`；用 `uv export --locked --no-dev` 匯出需求，`uv pip install --target … --python-platform x86_64-pc-windows-msvc` 裝進 `site-packages`，外加 pywebview 6.2.1。
2. 用 **Zig 0.13** 編譯 `packaging/launcher.c` + `launcher.rc` → `BodyweightCoach.exe`（GUI subsystem）。
3. `packaging/stage.py`：複製 `src/coach`、assets、config、knowledge、catalog、i18n、models 到 `win/`，並產生解除安裝清單 `remove-files.nsh`。
4. `makensis packaging/v3.nsi`（NSIS 3.11）→ `BodyweightCoach_V3_Setup.exe`。安裝到 `%LOCALAPPDATA%\Programs\BodyweightCoachV3`，**不需要系統管理員權限**。
5. 在 Windows 上跑 `BodyweightCoach.exe --smoke-test`。

`launcher.c`（57 行）做的事：找到自己所在資料夾 → **單一實例互斥鎖** `Local\NTHUBodyweightCoachV3`（已在執行就把舊視窗叫到前面）→ 用 `runtime\pythonw.exe -I -B packaging\desktop_entry.py` 啟動。`-I` 隔離模式，不吃使用者環境變數與 site-packages。

`desktop_entry.py` 同時支援兩種打包：非 frozen 時把 `src/` 加進 `sys.path` 並指定模型資料夾。

## 5. ⚠ repo 裡那個安裝檔

| 事實 | 影響 |
|---|---|
| `installer/BodyweightCoach_V3_Setup.exe`，149,554,589 bytes，經 `.gitattributes` 交給 **Git LFS** | 每次 clone／checkout 這個分支都會下載 150 MB（若有裝 git-lfs）；吃 LFS 頻寬額度 |
| 最後一次更新在 `c51bd67`（**V3.1**） | **不含 V3.2 的週計畫功能**（9d7b815、66f2350 在它之後）。作者自己也寫了：安裝檔不含之後的原始碼修正，需重新 build |
| `.gitignore` 用 `!installer/…` 特別放行 | — |
| 作者說明安裝檔**未簽章** | Windows SmartScreen 會警告 |

建議：Demo 用**原始碼啟動**（`Launch_Coach_Auto.bat` 或 `uv run python -m coach.web`）才是最新功能；安裝檔改放 GitHub Release，repo 裡移除（見 A7）。

## 6. 語音

`WINDOWS_APP.md`：「本版沒有預先生成的語音快取，沒有 WAV 時退回提示音與畫面提示」。也就是說**桌面版與新 clone 預設沒有語音**，必須在筆電上：

```powershell
uv sync --locked --group tts
uv run python -m coach.build cues       # 106 條 × zh_TW/en
```
（語音快取在 `data/cache/audio`；桌面版會從安裝目錄「只補不蓋」複製到 `%LOCALAPPDATA%\BodyweightCoach\data`，所以要給桌面版語音，得在 build 前先把 WAV 放進 `data/cache/audio`。）

## 7. CI（`.github/workflows/ci.yml`）

| 改動 | 版本 |
|---|---|
| 觸發分支加 `amar/**`，之後再加 `v2`、`V3`、`V3.*` | V2、V3 |
| 新增「Desktop server smoke」：`python -m coach.desktop --smoke-test`（用暫存資料夾） | V2 |
| `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`（Windows runner 印中文不炸） | V3 |
| 測試指令不變：`pytest -m "not camera and not model"` | — |

我無法從這個環境讀 GitHub Actions 的執行結果（API 權限），但在 Linux 上本地跑同一組測試全綠（A1 §6）。

## 8. 依賴

**`pyproject.toml`、`uv.lock` 在 v1 → V3 之間完全沒變**。好處：評審 `uv sync --locked` 的結果跟 v1 一樣，Reproduction 風險低。代價：pywebview 不在依賴裡（§1）。
