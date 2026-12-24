# E05 · A：課表執行流、目標自動停、+5 加碼 ＋ E：進步曲線

> 任務：A1（計畫存檔＋Today）、A2（SetController 自動停＋休息＋下一項）、A3（整場摘要）、A4（加碼）、E1（進步曲線）。
> 來源：11/24 `v2plan/03_…` Part C–D，依 V3 的程式結構落地。V3 的週計畫只「產生建議」；A 讓它**真的能做**。

---

## 1. A1：計畫存檔＋首頁「今天」

- V3 `/api/workout-plan` 回傳的計畫 JSON（以及 E03 聊天產生的菜單）多一個按鈕「設為本週計畫」→ `POST /api/plan/activate` → 存 `COACH_DATA_DIR/plans/active.json`：
  ```json
  {"id":"20261224_183000","created":"…","source":"rules|ai|chat","days":[
    {"weekday":"thursday","items":[
      {"card":"sq_chair","sets":2,"target":8,"unit":"reps","rest_s":90,"bonus":true},
      {"card":"pu_incline","sets":2,"target":8,"unit":"reps","rest_s":90,"bonus":true},
      {"card":"pl_knee","sets":2,"target":15,"unit":"seconds","rest_s":90}]}]}
  ```
- 首頁頂端「今天」區塊：今天的項目、預估時間、［開始今天的訓練］；今天不是訓練日 → 顯示下一個訓練日，並可「仍然現在練」。
- 計畫**每週重複**，直到換成另一份；檔案壞掉或動作卡不存在時當作沒有計畫，並提示重新建立。
- ［開始］由 A2 的 runner 執行整場。程式：`src/coach/web/plans.py`。
- 菜單（E03）也可以直接［開始］，不必存成週計畫（臨時菜單 `plans/adhoc.json`）。

## 2. A2：目標自動停＋整場執行

### 2.1 一組之內（`src/coach/engine/set_control.py`，放在 `SetSession` 裡）

```
COUNTING ──第 N 個有效下完成──► target_reached ＋語音「達標，做得好！」──語音播完──► 結束這一組
    └─ 次數型：剩 3、2、1 下各報一次；棒式：目標 ≥ 10 秒時，剩 5 秒報一次
```
（A4 的加碼會插在 `target_reached` 與結束之間。）

- **設定**：`session.target_reps`／`session.target_hold_s`，由 runner 用 CLI 覆寫傳入。兩個都沒設時沒有控制器，事件、語音、結算與自由練習逐幀相同（有測試）。
- **只看有效下**（棒式看有效秒數）：HALF_REP 等不會讓目標變近。
- **結束的時間**：等音效佇列播完，最多 `session.finish_max_s`（5 秒）。上限也管「音效裝置卡住」與「達標後鏡頭剛好斷掉」。
- **報數不擋安全提示**：報數是認知軌，L0 會立刻打斷它；也不會把排隊中的安全提示擠掉。
- 結算多一欄 `summary.target = {value, unit, left, reached}`；自由練習沒有這一欄。

### 2.2 整場（`src/coach/web/plan_runner.py`）

```
set ──達標／結束這組──► rest ──倒數完／跳過──► set … ──最後一組──► done
 └─ 引擎出錯、鏡頭打不開、伺服器重開 ──► paused：按「繼續」，從同一組重來
```
- **伺服器的一條執行緒推進**，瀏覽器與手機只顯示。重新整理、關掉頁面、開兩個分頁都不影響。
- **不會重複或跳過**：狀態在每次轉換時寫進 `plans/run.json`；按鈕帶著畫面上那一步的編號 `step`，編號不合就忽略。一場沒做完時按「開始」不會蓋掉它。
- **來源**：`run.json` 記著開始時選的來源（筆電／手機／合成），每一組都用同一個。
- **休息結束後沒有人**：新的一組停在架機檢查，等多久都不算完成。手機斷線也一樣，接回來才繼續。
- **每一組的結束方式**（`run.json` 的 `sets[].end`）：

  | `end` | 意思 | 接下來 |
  |---|---|---|
  | `target` | 達標 | 休息 → 下一組 |
  | `stopped` | 使用者按「結束這一組」 | 休息 → 下一組 |
  | `session_ended` | 做到一半按「結束整場」 | 整場結束（`status: ended`） |
  | `interrupted` | 出錯、來源沒了、伺服器關掉或當機 | 停住；繼續時**重做這一組** |

- **重開伺服器**後是 `paused`，不會自己打開鏡頭；首頁與 `/rest` 有「繼續」。休息到一半重開就接著休息。
- **頁面**：做組時 `/live`，其他時候 `/rest`（倒數＋下一組＋上一組結果）。兩頁由 `plan` 事件互相切換。
- **手機停在 `/cam`**：`plan` 事件（休息倒數、下一項、上一組結果）與 `tick.target`（剩餘次數）都走 `/ws/cam`。重連後立刻收到目前狀態。
- **休息日**：首頁列出每個訓練日的菜單，選一天就能「仍然現在練」。
- AI 分析正在用顯示卡時，等它做完再開始下一組。
- 上一場的 `run.json` 開新的一場時移到 `plans/runs/`。
- 整場進行中不能另外開始自由練習、重播或校準。

### 2.3 A3：整場摘要

每項：目標 vs 實際（有效／嘗試）、加碼、無效原因、Boss 戰（若有）；底部［精華重播（G）］［VLM 回顧（B）］［AI 總評］。

## 3. A4：「+5 加碼」

### 3.1 何時提議（在 TARGET_HIT 的瞬間，看最後 5 下）

| 條件 | 訊號（V3 已有） | 初始門檻 |
|---|---|---|
| 品質穩定 | 最後 5 下全有效 | 5/5 |
| 沒有安全警告 | 最後 5 下的 detector 次數 | 0 |
| **沒有明顯疲勞** | 向心時間：最後 3 下平均 ÷ 最前 3 下平均（`RepResult.con_s`；抬腿/開合跳因 `concentric_first` 已對調） | ≤ 1.25 |
| 節奏穩 | 離心時間變異係數 | ≤ 0.30 |
| 計畫允許 | 該項 `bonus: true`；非初學者第一週 | — |

加碼量：比值 ≤ 1.10 → +5；1.10–1.25 → +3（目標的 25% 為上限）。

### 3.2 接受方式：不用碰任何東西

語音「狀態很好，再 5 下！」→ **3 秒內 FSM 從 TOP 進入 DESCEND = 接受**；站起來、離開畫面、不動 = 婉拒（不扣分）。（F1 手勢完成後也可以「舉手 = 接受」。）

### 3.3 加碼中的停止條件（任一成立就停，並稱讚完成的部分）

1 下無效 ｜ 1 次安全警告 ｜ 向心時間 > 前 3 下平均 × 1.5 ｜ 加碼完成 → 「好，到這裡！多做了 3 下」

### 3.4 為什麼不只是「酷」

加碼結果是**餘力的量測**（類似 AMRAP/RIR）：記進錄檔 `summary.bonus = {offered, accepted, done, stop_reason, con_ratio}`，E1 進步曲線與 W4 週報都用它；之後的漸進規則（v2plan/03 C.5）可以直接吃這個資料。簡報講法：「向上推的速度變慢就是疲勞——RepFSM 本來就記錄每一下的向心時間，我們把它變成教練的判斷。」

### 3.5 新語音 cue

A2 已加入（中英；認知軌，沒合成時只響警示音）：`cue_count_3`、`cue_count_2`、`cue_count_1`、`cue_hold_almost`、`cue_target_hit`、`cue_rest_over`、`cue_session_done`。
A4 再加：`cue_bonus_offer_5`、`cue_bonus_offer_3`、`cue_bonus_done`、`cue_bonus_stop`。

合成（需要網路；文字沒變的會跳過）：`uv sync --locked --group tts`，再 `uv run python -m coach.build cues`。

## 4. 測試

| 測試 | 內容 |
|---|---|
| `test_set_control.py` | 餵假的 rep 事件序列：正常達標、達標前就有無效下、加碼接受、加碼婉拒、加碼中無效/警告/變慢、棒式達標 |
| 合成 E2E | `sim/rig.py` 加 `fatigue_curve`（後幾下週期變長）→ 不提議加碼；穩定節奏 → 提議 |
| runner | 3 項菜單用合成來源從頭跑到尾；中途殺掉行程 → 重開後從正確的組繼續 |

## 5. E1：進步曲線（insights 新分頁）

- 每個動作家族一張圖：x = 日期，y = 每組最佳有效下數；點的顏色 = 卡片難度（1–5，單一色系由淺到深）；滑過顯示卡名、旋鈕值（例如 K1 = 20°）。
- 「難度分數」= 卡片難度 + 旋鈕偏移（伏地挺身用 K1：傾角越低越難，線性映射到 0–1）——**這是旋鈕系統獨有的連續難度**，一般 App 只能畫次數。
- 加碼的組用星號標記。
- 資料來源：`recording/insights.py::history()` 的列＋`meta.summary.prescription.knobs`＋`summary.bonus`。
- 畫法：沿用 insights 頁的純 canvas/SVG（不加前端函式庫，保護 D18）。
- 測試：`test_insights.py` 加 3 組不同難度的假錄檔 → 回傳的序列與難度分數正確。
