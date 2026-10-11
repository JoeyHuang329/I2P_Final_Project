# 05 · Colab Pro 與 Google Drive（T0.5）

> 目標**不是跑模型**，而是在 W0 就量出「筆電 → Drive → Colab」這條路的速度，因為 W8 的 Tier-3
> 每段錄影是 100–400 MB。若上傳一段要 10 分鐘，現在知道比 W8 才知道好。

## 一次性設定

1. Google Drive 建資料夾 `MyDrive/coach/bench/`
2. （選用，W8 會用）rclone：`rclone config` → New remote → 名稱 `gdrive` → 類型 `drive` → scope `drive.file` → 瀏覽器授權。
   測試：`rclone lsd gdrive:`
3. Colab：開 `notebooks/00_smoke.ipynb`（File → Upload notebook，或從 GitHub 開啟），
   `Runtime → Change runtime type → GPU`

## 量測步驟

```powershell
uv run python tools/make_bench_file.py          # data\bench\bench_50MB.bin + .sha256
# A. 瀏覽器上傳到 MyDrive/coach/bench/，手機碼表計時
# B. 或 rclone（數字更客觀）：
rclone copy $env:COACH_DATA_DIR\bench\bench_50MB.bin gdrive:coach/bench --progress --stats-one-line
```

在 Colab 依序執行 6 個 cell：把 `.sha256` 內容貼到 Cell 3、上傳秒數填到 Cell 5。
結果寫到 `MyDrive/coach/w0_colab_result.json`；下載後放到 `docs/devlog/w0_colab_result.json` 並 commit。

## 結果怎麼用（W8 的決策，附錄 C §5.2）

| 50 MB 上傳時間 | W8 上傳模式 | 能拿到什麼 |
|---|---|---|
| < 60 s | `full` | 完整網格：脊椎、骨盆、旋轉 |
| 60–300 s | `subsampled`（每 3 幀取 1） | 同上，時間解析度 10 fps |
| > 300 s | `keypoints_only` | 只有 3D 關節，**消融 4 價值大減** |

Notebook 的 Cell 5 會直接印出 `w8_upload_mode_hint`。

## 注意

- **隱私**：W0 只上傳隨機位元組，沒有任何影像。受試者影片上雲前，同意書要有雲端條款（計畫 T5.6）。
- Colab Pro 的 GPU 型號不固定（T4 / L4 / A100），這個數字記下來就好，W8 再看當下拿到什麼。
- 計畫書範例的 `np.random.rand(3000,33,3)` 只有約 1.2 MB 且可壓縮，量不到真實速度；改用 `make_bench_file.py` 的 50 MB 隨機位元組。

## W1 修正之後：Colab 也是「第二台機器」（`notebooks/01_colab_env_check.ipynb`）

您的開發用 GPU 機器就是 Colab Pro（Linux），所以 T0.7「兩台機器 env_report 一致」的第二台就是它。

| 步驟 | 做法 |
|---|---|
| 1. 建 token | GitHub → Settings → Developer settings → **Fine-grained token**：只選 `JoeyHuang329/I2P_Final_Project`、**Contents: Read-only** |
| 2. 存進 Colab Secrets | 左側 🔑 → `GH_TOKEN` → 打開 Notebook access（**不要**寫進 cell；notebook 會進 Git） |
| 3. 開 notebook | File → Open notebook → GitHub 分頁 → 勾「Include private repos」→ 選 `01_colab_env_check.ipynb` |
| 4. 跑 Cell 1–5 | clone → `pip install uv` → `uv sync --locked` → `pytest` → `env_report` 存到 `MyDrive/coach/env/` |
| 5.（W2 起）Cell 6 | 筆電錄的 session 上傳到 `MyDrive/coach/sessions/`，Colab 重播，次數與判定應**完全相同** |

**為什麼 Linux 上不會遇到筆電的 SSL / pytest 問題**：那兩個是 Windows Smart App Control 擋未簽章執行檔造成的（見 `06_windows_troubleshooting.md`），Linux 沒有這個機制。所以 Colab 全綠、筆電紅 → 先懷疑環境，不是程式。

> Colab 的 Python 是 3.12，但 `uv` 會依 `.python-version` 自己下載 3.11，跟筆電一致。第一次約 1–2 分鐘。
