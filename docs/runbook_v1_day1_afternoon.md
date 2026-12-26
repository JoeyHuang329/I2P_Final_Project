# Runbook v1 · Day 1 下午（程式碼包 B：網頁、卡片、自檢）

> 2026-11-22 ｜ 對應 `04_MVP兩日衝刺計畫.md` §2 的下午 1、下午 2
> 專案資料夾 `D:\Projects\coach`；PowerShell 7；不用 conda、不用 WSL；**不需要 Docker**
> 前提：包 A 與 A.1 已套用並 commit（`git log --oneline -3` 看得到 `pack-a.1`）

---

## 0. 這一包做了什麼（30 秒版）

- `uv run python -m coach.web` 開瀏覽器，**全程滑鼠**：選動作 → 看卡片 → 開始 → 結算
- 每張卡有示範人偶（會動）、正反面肌群圖、「這是哪些肌肉？」（證據等級與出處）、鏡頭擺位圖
- 首頁有開機自檢（9 項，紅燈附中文修復步驟）、站立校準按鈕、錄播模式
- 執行中拔鏡頭：畫面顯示「正在重新連線」，插回去同一組繼續
- 評審模式：`--profile judge`（只畫骨架、閒置 60 秒回首頁、隱藏除錯按鈕）

## 1. 套用（約 10 分鐘）

```powershell
Set-Location D:\Projects\coach
git status --short                         # 應該是空的
git switch v1
git apply --check $HOME\Downloads\coach_pack_b_增量.patch   # 沒有輸出 = 可以套
git apply $HOME\Downloads\coach_pack_b_增量.patch
uv sync --locked                           # 會新裝 fastapi、uvicorn、jinja2、python-multipart、httpx
```

> patch 套不上（例如包 A.1 沒套）→ 改用 `coach_pack_b_累積.patch`：先 `git switch main; git switch -c v1b`，再套累積版（包含 A、A.1、B）。

## 2. 下午 1：驗收（約 20 分鐘）

| # | 指令 | 通過條件 |
|---|---|---|
| 2.1 | `uv run python -m pytest -q` | **348 passed、2 skipped**（Windows 約 3–4 分鐘） |
| 2.2 | `uv run python -m ruff check src tests tools` | `All checks passed!` |
| 2.3 | `uv run python -m coach.kb validate knowledge/packs/vanilla_v0.yaml` | 第一行 `OK`（警告可以忽略） |
| 2.4 | `uv run python tools/lang_share.py` | Python 約 94% |
| 2.5 | `uv run python -m coach.web --profile synthetic` | 瀏覽器自動開啟；首頁三個動作有圖；點進任一張卡按「用合成人偶試跑」→ 自動跳到結算頁 |

驗收過了就 commit：

```powershell
git add -A
git commit -m "pack-b: web UI, EngineService, health, knowledge packs, build tools"
git push
```

### 2.6 語音（若上午還沒做）

```powershell
uv sync --locked --group tts
uv run python -m coach.build cues          # 97 句 × 2 語言；edge 失敗會自動改用 SAPI
uv sync --locked
```

### 2.7 卡片圖片（通常不用做）

圖片已經在 repo 裡。只有改了 `catalog/*.yaml`、知識包或 `assets/bodymap/` 之後才需要重畫（首頁的「卡片圖片」會亮黃燈提醒）：

```powershell
uv run python -m coach.build musclemap mannequin
```

## 3. 下午 2：網頁實機（約 2 小時）

### 3.1 啟動

```powershell
uv run python -m coach.web --set session.subject_id=s01
# 或雙擊 tools\setup\start_coach.cmd
```

終端機會印出 `[web] http://127.0.0.1:8765/`。**這個視窗不要關**；關掉就是結束伺服器（Ctrl+C 也可以）。

### 3.2 首頁自檢

| 項目 | 期待 | 不是的話 |
|---|---|---|
| 變化目錄、知識包、卡片圖片 | ✓ | 看「修復步驟」欄 |
| 語音 | ✓（有做 2.6）或 ✗（只有提示音） | 做 2.6 |
| 姿勢模型 | ✓ | `uv run python tools/fetch_models.py` |
| 鏡頭 | ✓ `index=0 api=msmf 1280x720@30` | 關掉 Teams／Zoom；Windows 相機權限 |
| 站立校準 | ✓ 或 ! | 按首頁的「站立校準」（3.3） |
| 中文字型、資料夾 | ✓ | 見修復步驟 |

### 3.3 站立校準（每次移動鏡頭後）

首頁 →「站立校準」→ 面對鏡頭站直、手自然下垂、不要動約 3 秒 → 自動回首頁顯示「校準完成」。之後網頁開的每一組都會**自動載入**這份校準（CLI 仍要 `--calib`）。

### 3.4 九張卡走一遍（E1 的判斷依據）

鏡頭擺位照卡片頁的「鏡頭擺位」圖（與 `runbook_v1_day1.md` §4.1 相同）。每張卡：

1. 首頁 → 動作 → 卡片 → **開始**
2. 進行中頁面：左邊是預覽，右邊是計數、相位、提示文字、架機檢核清單、起始姿勢的即時數值
3. 架機檢核通過後**再**擺好起始姿勢（伏地挺身趴下撐好；深蹲面對鏡頭站好）
4. 做 5 下 → 按「**結束這一組**」→ 結算頁

| 卡片 | 必做 | 特別看 |
|---|---|---|
| `pu_wall`、`pu_incline`、`pu_knee`、`pu_std`、`pu_narrow` | ✅ | 起始姿勢有沒有說話、計數合理、結算頁的「變化符合度」 |
| `sq_chair`、`sq_std`、`sq_wide` | ✅ | 兩段式：右側出現「請轉成側面」後轉身，多久開始計數 |
| `sq_split` | ✅（E3：可降級） | 前腳判斷、每腳一組 |

**E1 判定**：MVP 範圍內的伏地挺身／深蹲卡都能走到結算頁 → Demo 以網頁為主；否則 CLI 為主、網頁列為「已建置、驗證中」。

### 3.5 三個 Robustness 小測試

| 測試 | 做法 | 通過條件 |
|---|---|---|
| 切語言 | 進行中或任何頁面按右上角「English」 | 畫面與下一句語音都換成英文；再按換回中文 |
| 拔鏡頭（R2） | 只有外接鏡頭時能做；內建鏡頭可改成在**另一個程式開鏡頭**（例如 Windows 相機 App）後再關掉 | 右側出現「鏡頭中斷，正在重新連線…」；恢復後同一組繼續，不當機 |
| 錄播模式 | 首頁「錄播模式」→ 任一筆「播放」 | 與當時錄的流程相同，結算次數一致 |

> 內建鏡頭沒辦法真的拔。若 Windows 相機 App 搶不走鏡頭（MSMF 常可共用），這項改到 W8 用 iPhone 橋接（USB 可拔）再測，下午 2 記「未測（內建鏡頭）」即可。

### 3.6 評審模式（5 分鐘）

```powershell
uv run python -m coach.web --profile judge
```

確認：預覽只有骨架（沒有除錯文字）、卡片頁沒有「用合成人偶試跑」、在非進行中頁面停 60 秒會回首頁。

## 4. 常見狀況

| 狀況 | 原因 | 先試 |
|---|---|---|
| 瀏覽器沒自己開 | 防毒或預設瀏覽器設定 | 手動開 `http://127.0.0.1:8765/` |
| `address already in use` | 上一次的伺服器還在 | 關掉舊視窗；或 `--port 8766` |
| 首頁「鏡頭」紅燈 | 被 Teams／Zoom 佔用 | 關掉後按「重新檢查」 |
| 進行中頁面右邊一直「連線中…」 | 沒有一組在跑（例如重新整理了舊頁面） | 回首頁重新開始一組 |
| 預覽是灰色方塊 | 鏡頭還在開（約 1–2 秒）或已結束 | 等 2 秒；仍是灰色就看終端機錯誤 |
| 只有「嗶」沒有人聲 | 語音沒合成 | 2.6 |
| 結算頁「這個旋鈕這組無法判斷」 | 這個擺位量不到（例如側面量不到手距），**這是設計** | — |
| 終端機出現 `Traceback` | 引擎例外（這一組已自動存檔） | 照 §5 回報，附整段 Traceback |

## 5. 回報格式

沿用 `回報清單_Day1上午.md` 的格式，每張卡一行；網頁專屬的請多寫：

```
[Day1-下午2] 卡片: sq_std  介面: 網頁  鏡頭: 正面→側面 2.8m 腰高  校準: 有（網頁按鈕）
走到結算: 是   轉身後幾秒開始: 約 3 秒   次數: 4/5（我數 5）
結算頁變化符合度: 寬度 1/1、行程 4/5
問題: 第 3 下 HALF_REP，但我覺得有蹲到
錄檔: 2026-11-22_150312_s01_squat_lateral
```

## 6. 退回

```powershell
git switch v1
git reset --hard HEAD~1                    # 只在「已 commit 包 B、要整包退掉」時用
# 還沒 commit：git restore . ; git clean -fd src/coach/web src/coach/kb src/coach/build knowledge/packs assets
```
