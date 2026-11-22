# 實作歷程 · 程式碼包 C（v1 · Day 2）

> 2026-11-23 ｜ base：`e67ac7c`（pack-b）→ `pack-c`
> 範圍：Day 2 上午 2 的「評測工具＋報告骨架」，加上 Day 1 實機回報的架機檢核問題
> 結果：**360 passed、2 skipped**；ruff 全過；乾淨 clone 套累積 patch 驗證過

---

## 1. 這一包要解決的問題

| # | 問題（來源） | 為什麼現在做 |
|---|---|---|
| C-1 | 「光線」與「骨架」那一格**有時過、有時不過**，不知道條件（您 11/21、11/23 的實機回報） | 每一組都卡在這裡；不先解決，Day 2 自錄的 7 段每段都要多花幾分鐘 |
| C-2 | Mentor 的四條承諾都要「tests and verifications」，但還沒有任何把**真人錄檔**變成數字的工具 | 新原則把驗證集中成一批；這一包就是那一批的工具。工具先做好，數字之後一次填 |
| C-3 | `tools/golden.py` 只記 `exercise`／`view`，重播時**卡片沒有套用**：K1–K4、卡片的 FSM 門檻（例 `pu_incline` 的 95°）都不會被檢查 | Demo 備援要轉成黃金錄檔；不修的話回歸測試保護的是錯的設定 |
| C-4 | 報告要英文、要能重產生；手寫的數字一改門檻就過時 | E8：報告是產物，不是手稿 |

## 2. C-1：架機檢核

### 2.1 診斷

讀 `src/coach/engine/setup_check.py`：`_lighting` 回傳 pass 的條件是**兩個都要成立**：

```
人體外框內平均亮度 ≥ 45   AND   原始骨架 − 平滑骨架 的 1 秒 RMS ÷ 軀幹長 ≤ 0.03
```

第二個條件是 W3 加的（光線差 → 骨架抖，用抖動當作光線的間接指標），但它同時也對「人在動」有反應：One Euro 平滑骨架會落後原始骨架，人一動差值就變大。所以使用者在調整姿勢時「光線」紅，停下來 1 秒又綠——看起來是隨機的。

另外兩個常見的「有時候」：
- 亮度只算人體外框：深色衣服、背光時人身上的亮度會比房間低很多。
- 「全身入鏡」要求看得到的關節都離邊緣 ≥ 3%：側面站時腳尖、手很容易貼到左右邊。

### 2.2 決定

| 選項 | 優點 | 缺點 | 決定 |
|---|---|---|---|
| A. 只改說明文字 | 零風險 | 一格兩義，還是看不懂 | ✗ |
| B. **拆成「光線」＋「保持不動」兩格**，每格顯示數值與範圍 | 一格一義；數字讓使用者自己判斷差多少 | 清單多一列；測試要改 | ✓ |
| C. 拿掉抖動條件 | 更容易過 | 失去「骨架不穩就不開始」的保護（之後的計數、處方都靠穩定骨架） | ✗ |

門檻**沒有改**（亮度 45、抖動 0.03、邊緣 3%）：依新原則，先讓使用者看得到數字，再用 `setup_doctor` 的統計決定要不要調（裁決 I-3）。

### 2.3 實作

- `CheckResult` 加兩個欄位：`lim`（合格範圍，給 UI 顯示）、`joints`（full_body 失敗時是哪幾個關節）。frozen dataclass，舊程式碼不受影響。
- `_lighting` 只查亮度；新的 `_steady` 共用同一個抖動視窗。檢核順序：全身、距離、水平、視角、光線、**保持不動**、單人。
- `_full_body` 用 `fields(Joints)` 把索引反查成名稱（`wrist_right`），失敗時記下來。
- `coach/app/setup_text.py`：`describe(check)` = 原因＋數值＋範圍＋關節名稱。OpenCV 疊圖、網頁 SSE、`setup_doctor` 共用；所有文字在 `i18n/*.yaml`（`check.show.*`、`joint.*`），程式碼裡沒有中文字串（`test_contracts` 守著）。
- 疊圖面板從 360 px 加寬到 470 px（中英文都實際渲染檢查過，不會超出）。
- `tools/setup_doctor.py`：純文字，每 0.5 秒一行；結束印每格失敗的時間比例與最常見原因；`--scenario T3` 先印出 `docs/setup_test_scenarios.md` 對應段落。
- 新增 3 個測試：七格的順序與名稱、暗室只讓光線失敗而保持不動通過、說明文字含數值與中英文關節名稱。

## 3. C-2：評測工具（`src/coach/eval/`）

### 3.1 設計原則

1. **Replay-first**：評測永遠用「現在的程式」重播錄檔的骨架（`tier1.npz`），不重跑 MediaPipe。這樣改了門檻，只要重跑報告，不用重錄。
2. **live 與 replay 並列**：live 是使用者當時聽到的（處方迴圈是互動的，使用者會照提示修正），replay 是程式現在的判斷。兩者不同時，報告會顯示。
3. **重播要和錄製時一模一樣的條件**：卡片（`session.variation`）、K4 開關（`slow_eccentric`）、**錄製當下的校準**（`meta.calibration_at_start` 寫到暫存 JSON 再載入）。少一個，視角信心與閾值放寬倍數就不同（未校準時 ×0.6 信心、安全閾值 ×1.25）。
4. **Ground truth 是人填的**：`docs/mvp/ground_truth.csv` 放在 repo（小、可審查、有版本）；錄檔本身留在 `COACH_DATA_DIR`。`gt-template` 從 `meta.json` 自動帶入卡片、condition、慢慢下，人只填次數與錯誤。
5. **目標先定、後看結果**：報告表上的目標（例：計數完全正確率 ≥ 0.8）在沒有任何真人資料前就寫死（裁決 I-5）。

### 3.2 模組

| 模組 | 做什麼 | 關鍵細節 |
|---|---|---|
| `gt.py` | CSV 讀寫、範本、upsert | 相容 Day 2 準備文件的舊欄位（`my_count_valid`…），舊的 `my_error_reps "3,6"` 從 condition 推回代碼（`error:PU_SAG+K3` → PU_SAG；K1–K4 不是安全問題） |
| `replay.py` | 用錄檔自己的卡片／K4／校準重播 | `audio.backend='null'`（OmegaConf 會把沒引號的 `null` 當成 None） |
| `counting.py` | 有效／嘗試次數：replay、live vs 人數 | 指標：完全正確率、MAE、每下錯誤率 \|Δ有效\|÷真實有效；每段一張「每一下最低角度」長條圖（門檻虛線、K3 範圍色帶） |
| `prescription.py` | 處方確認率、確認時間、靜態旋鈕 vs 實測 | 預設用 **live** 摘要（互動的），可選 replay；容許誤差 K1 ±5°、K2 ±0.15 |
| `safety.py` | 每一下：人標的錯誤 vs 重播偵測到的 → TP／FP／FN | 只算 `BUILDERS` 裡的安全代碼；延遲只用**相機來源**的錄檔（合成／重播的時間戳不是 perf_counter） |
| `latency.py` | 偵測 ↔ 提示配對、分段延遲 | 從 `tools/latency_report.py` 搬來共用；新增 `confirm_to_sound_ms`（確認那一幀 → 聲音出 DAC），這才是「≤ 200 ms」該量的區段——確認窗（80–120 ms）是刻意的防抖，不是處理延遲 |
| `report.py` | `docs/mvp/MVP_REPORT.md` | 英文；缺資料一律 `⟨TBD⟩`；語音 bank 沒在這台機器合成時顯示 `⟨TBD⟩` 而不是 0；可吃 pytest 的 junit XML |

CLI：`tools/eval.py`（子指令）；`tools/eval_counting.py`、`eval_prescription.py`、`eval_safety.py`、`mvp_report.py` 是 Day 2 準備文件裡承諾過的名稱，做成別名。`tools/mvp_report.ps1` 一次跑完測試＋報告＋最新延遲。

### 3.3 延後的

| 項目 | 為什麼延後 | 到哪 |
|---|---|---|
| `eval_view`（真人 φ 下各特徵誤差） | 需要真人在多個角度錄，屬於驗證批次 | 第四階段 |
| InfiniteRep 轉檔與外部計數評測 | 需要下載 1k 影片、跑 MediaPipe；驗證批次 | 第四階段 |
| 每一下的完整訊號曲線（不只最低點） | replay 不錄檔，要另外接 per-frame hook；長條圖已足夠回答「為什麼這下不算」 | 有需要再做 |

## 4. C-3：golden.py

`add()` 現在把 `session.variation`、`slow_eccentric` 寫進 `expected.json`；`replay()` 讀到就加 `session.variation=…`、`session.slow_eccentric=true`。舊的黃金錄檔沒有這兩欄，行為不變。`add()` 印路徑時，目的地不在 repo 內（測試用暫存目錄）也不會崩。新增測試：合成 `pu_std`＋慢慢下 → add → replay → 卡片與 K4 都在。

## 5. 過程中遇到的問題

| 問題 | 怎麼發現 | 處理 |
|---|---|---|
| `audio.backend=null` 被 OmegaConf 解析成 Python `None`，pydantic 拒絕 | `test_eval` 第一次跑 | 改成 `audio.backend='null'` |
| `setup_text.py` 的頓號「、」是中文字串常數，會被 `test_contracts` 擋 | 寫的時候想到 | 移到 i18n：`joint.sep` |
| 英文說明重複：「Hold still  Hold still for about 1 s」 | 實際渲染疊圖截圖 | 原因文字改成「still moving, freeze for ~1 s」 |
| `golden.add` 用 `relative_to(REPO_ROOT)` 印路徑，在暫存目錄崩潰 | 新測試 | `is_relative_to` 判斷 |
| `gt-template` 會把使用者過去所有實驗錄檔都加進來 | 想到您 Day 1 錄了很多次 | 加 `--since 2026-11-23` |
| `setup_doctor` 的 f-string 隱式串接接上括號運算式，變成函式呼叫 | ruff 修正後自己重讀 | 拆成變數 |

## 6. 驗證

- `pytest`：360 passed、2 skipped（新增 `test_eval.py` 8 個、`test_setup_check.py` 3 個、`test_golden.py` 1 個）。
- `test_eval` 用兩段合成錄檔（`pu_std` 第 2 下塌腰、`sq_std` 正常）走完整條：範本 → 填 GT → replay 與 live 一致 → 計數完全正確 1.0 → PU_SAG TP=1 → 處方確認率 1.0 → 報告含 `⟨TBD⟩`。
- 疊圖中英文各渲染一次目視檢查。
- 乾淨 clone（`main` + 累積 patch）`uv sync --locked` 後全套測試通過。

## 7. 要您回報的（新增 R-25～R-30，見回報追蹤清單）

架機情境回報表、7 段自錄的 ground truth、`MVP_REPORT.md` 第一次產生的結果、K1 實測角度（選做）、`setup_doctor` 在您房間 T1 的統計、Demo 預演計時。
