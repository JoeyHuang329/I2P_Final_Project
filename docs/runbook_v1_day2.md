# Runbook v1 · Day 2（程式碼包 C：架機檢核說明、評測工具、MVP 報告）

> 2026-11-23 ｜ 對應 `04_MVP兩日衝刺計畫.md` §3（Day 2），依「能先假設、之後再驗證的都往後挪」縮成最小版
> 專案資料夾 `D:\Projects\coach`；PowerShell 7；不用 conda、不用 WSL；**不需要 Docker**
> 前提：包 B 已套用並 commit（`git log --oneline -1` 看得到 `pack-b`）

---

## 0. 這一包做了什麼（30 秒版）

- **架機檢核看得懂了**：「光線」只查亮度；新增「保持不動」一格（原本藏在光線裡）。每一格失敗時直接顯示**實際數值、合格範圍、看不到哪個關節**（網頁、OpenCV 視窗、終端機都一樣）。
- `tools/setup_doctor.py`：純文字逐格診斷＋15 個測試情境（`docs/setup_test_scenarios.md`）。
- **評測工具**：`tools/eval.py`（`gt-template`、`gt-set`、`replay`、`counting`、`prescription`、`safety`、`report`）；用「現在的程式」重播您的錄檔，對照您數的次數。
- `docs/mvp/MVP_REPORT.md`：英文、自動產生；缺真人資料的格子顯示 `⟨TBD⟩`。
- `tools/golden.py` 修正：黃金錄檔現在會記住卡片與「慢慢下」開關，重播時套用（之前只記動作與視角，K1–K4 都不會被檢查）。

## 1. 套用（約 5 分鐘）

```powershell
Set-Location D:\Projects\coach
git status --short                         # 應該是空的（有改動先 commit 或 stash）
git switch v1
git apply --check $HOME\Downloads\coach_pack_c_增量.patch   # 沒有輸出 = 可以套
git apply $HOME\Downloads\coach_pack_c_增量.patch
uv sync --locked                           # 這一包沒有新套件
```

> 套不上（例如您改過 `setup_check.py` 或 `golden.py`）→ `git apply --3way $HOME\Downloads\coach_pack_c_增量.patch`，衝突的檔案會有 `<<<<<<<` 標記，貼給我。
> 整包重來：`git switch main; git switch -c v1c` 再套 `coach_pack_c_累積.patch`（包含 A、A.1、B、C）。

## 2. 驗收（約 10 分鐘）

| # | 指令 | 通過條件 |
|---|---|---|
| 2.1 | `uv run python -m pytest -q` | **360 passed、2 skipped**（Windows 約 4 分鐘） |
| 2.2 | `uv run python -m ruff check src tests tools` | `All checks passed!` |
| 2.3 | `uv run python tools/setup_doctor.py --profile synthetic --variation pu_std --seconds 3` | 每行 ✓，最後「第一次全部通過並維持 1 秒：t=1.0s」 |
| 2.4 | `uv run python tools/eval.py --help` | 印出子指令清單 |

```powershell
git add -A
git commit -m "pack-c: setup-check split, setup_doctor, eval tools, MVP report"
git push
```

## 3. 架機檢核：先玩 15 分鐘（解決您卡住的地方）

```powershell
uv run python tools/setup_doctor.py --variation pu_std --seconds 30
```

照 `docs/setup_test_scenarios.md` 做 T1–T4、T7、T10、T11、T13（其餘有空再做），把文件最後的回報表填一填。最重要的三個結論先講：

1. **架機檢核請站著做**，趴下之後由「處方確認」接手。
2. 「保持不動」是**連續 1 秒**都不能動；轉頭看螢幕也算動。
3. 「光線」只算**您身上**的亮度：深色衣服、背光都會讓它變低。

> 網頁上也看得到同樣的說明：「架機檢核」清單每一格紅的時候，後面會接數值。

## 4. 最小自錄：7 段（約 40 分鐘）

依新原則，22 段縮成 7 段：4 張代表卡各 1 段「刻意做錯」＋3 段 Demo 備援。段號沿用 `Day2_準備_自錄與Demo腳本.md`，**怎麼做**也照那份文件。

```powershell
$calib = Join-Path ($env:COACH_DATA_DIR ?? "D:\Projects\coach\data") "calib\last_standing.json"
```

下表的指令都接在 `uv run python -m coach --subject s01 --calib $calib` 後面（例：`uv run python -m coach --subject s01 --calib $calib --variation sq_std --slow --condition "error:K4+K3"`）。

| 順序 | 段 | 鏡頭 | 指令（接在前綴之後） | 為什麼要這段 |
|---|---|---|---|---|
| 1 | 14 | A 組（腰高、3 m） | `--variation sq_std --slow --condition "error:K4+K3"` | 兩段式深蹲、K2、K3、K4 |
| 2 | 20 | A 組 | `--variation sq_wide --slow --condition demo_backup` | Demo 備援 |
| 3 | 4 | B 組（0.5 m 高、正側面、2–2.5 m） | `--variation pu_incline --condition "error:K1+PU_SAG"` | K1 修正、塌腰警告 |
| 4 | 8 | B 組 | `--variation pu_std --condition "error:PU_SAG+K3"` | 塌腰、半程（R-04 一起看） |
| 5 | 19 | B 組 | `--variation pu_incline --condition demo_backup` | Demo 備援 |
| 6 | 21 | B 組 | `--variation pl_std --condition demo_backup` | Demo 備援（棒式） |
| 7 | 10 | C 組（斜側 45–65°、2 m） | `--variation pu_narrow --condition "error:K2"` | K2 窄距、D8（不符照樣計數） |

每換一組鏡頭位置，先做一次站立校準（網頁首頁按鈕，或 `uv run python -m coach --no-record` 按 `c`）。

**每段錄完，立刻填 ground truth**（趁還記得）：

```powershell
uv run python tools/eval.py gt-template --since 2026-11-23     # 第一次：替今天的錄檔各加一列空白
uv run python tools/eval.py gt-list                             # 看有哪些列
# 段 8 的例子：做了 8 下、您覺得算數的 4 下、第 3、6 下塌腰
uv run python tools/eval.py gt-set 2026-11-23_101500_s01_pushup_lateral --attempted 8 --valid 4 --faults "3:PU_SAG;6:PU_SAG"
```

- `--valid` 是**您自己判斷**的有效次數，不是系統說的（否則評測只是在驗證自己）。塌腰、半程那幾下都不算有效。
- `--faults` 只寫**安全問題**（`PU_SAG`、`SQ_VALGUS`、`PL_SAG`），旋鈕不符（K1–K4）不用寫。
- 檔案在 `docs/mvp/ground_truth.csv`，也可以直接用 Excel 開來改（存成 CSV UTF-8）。
- 若您之前已經照 Day 2 準備文件的舊欄位（`my_count_valid…`）填過，工具讀得懂，下次存檔時會自動換成新欄位。

### 4.1 量 K1（選做，5 分鐘）

`pu_incline` 段錄的時候，用手機的水平儀 App 量「腳尖到手腕」那條線與地面的夾角（或量手撐處高度 h 與腳尖到手的水平距離 d，角度 = atan(h/d)）：

```powershell
uv run python tools/eval.py gt-set <段4或段19的資料夾> --knobs "incline=22"
```

## 5. 跑評測與報告（約 10 分鐘）

```powershell
uv run python tools/eval.py replay <任一段資料夾>          # 先看一段：live vs replay、每一下的最低角度
pwsh tools/mvp_report.ps1                                    # 測試 + 計數 + 處方 + 安全 + 延遲 → MVP_REPORT.md
```

產出：

| 檔案 | 內容 |
|---|---|
| `docs/mvp/MVP_REPORT.md` | 英文總表：四條承諾 × 指標 × 目標 × 結果 |
| `docs/mvp/eval/counting.md`、`figs/*_rom.png` | 每段「您數的 vs 重播 vs 現場」；每一下的最低角度長條圖（綠＝有效、紅＝無效，虛線＝門檻） |
| `docs/mvp/eval/prescription.md` | 處方確認率、確認花幾秒、K1／K2 與實測的誤差 |
| `docs/mvp/eval/safety.md` | 每個偵測器的 TP／FP／FN、警告延遲分段（目標 ≤ 200 ms） |
| `docs/devlog/w3_latency/internal_<最新>.md` | 最新一段的延遲拆解 |

> **live 與 replay 不同是正常的**：live 是您當時聽到的，replay 是**現在的程式**重算。之後改門檻（例如 R-04 的半程），只要重跑 `report`，不用重錄。

## 6. 黃金錄檔（Demo 備援 3 段）

```powershell
uv run python tools/golden.py add "D:\proj\data\sessions\<段19>" --name s01_pu_incline_demo --expect-valid 3 --expect-attempted 5 --note "demo backup; rep 3 sag, rep 5 half"
uv run python tools/golden.py add "D:\proj\data\sessions\<段20>" --name s01_sq_wide_demo --expect-valid <您數的> --expect-attempted <您數的>
uv run python tools/golden.py add "D:\proj\data\sessions\<段21>" --name s01_pl_std_demo --expect-breaks 1
uv run python tools/golden.py check
```

這一包起，`expected.json` 會多兩個欄位 `variation`、`slow_eccentric`；重播時會套用卡片的門檻與處方。

## 7. 下午：截圖、預演、tag

見 `Mentor_Demo_問答與繳交檢查表.md`。最後：

```powershell
git add docs/mvp tests/data/golden
git commit -m "mvp: ground truth, golden recordings, MVP report"
git tag v0.9.0-mvp
git push; git push --tags
```

## 8. 出問題時

| 症狀 | 原因 | 處理 |
|---|---|---|
| `recording not found: ...` | 資料夾名稱打錯，或 `COACH_DATA_DIR` 不同 | `gt-list` 看名稱；或給完整路徑 |
| `report` 很慢 | 每段都用目前的程式重播（無影像，約 2–5 秒一段） | 正常；`--no-figs` 可省一點 |
| 報告的 counting 一直是 `⟨TBD⟩` | 那幾列沒填 `true_attempted`／`true_valid` | `gt-set ... --attempted --valid` |
| 延遲一直是 `⟨TBD⟩` | 只有**相機來源**而且**有安全警告**的錄檔才算 | 段 4、8、19 至少要有一次塌腰 |
| `pwsh` 找不到 | 您在 Windows PowerShell 5.1 | `powershell -File tools/mvp_report.ps1` 也可以 |
