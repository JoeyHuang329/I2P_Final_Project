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
- A1 的［開始］只打開第一項的動作頁，其他項自己照順序點；A2 完成後改由 runner 接手。程式：`src/coach/web/plans.py`。
- 菜單（E03）也可以直接［開始］，不必存成週計畫（臨時菜單 `plans/adhoc.json`）。

## 2. A2：`SetController`＋整場執行

### 2.1 一組之內（`src/coach/engine/set_control.py`，放在 `SetSession` 裡）

```
COUNTING ──第 N 個有效下完成──► TARGET_HIT ──(加碼條件不成立)──► 語音「完成！」→ 1 秒後自動結束這組
    │                               └──(成立，A4)──► BONUS_OFFER ──3 秒內繼續動──► BONUS ──停止條件──► 結束
    │                                                     └──沒動作／站起──► 語音「很好，休息」→ 結束
    └─ 倒數：剩 3、2、1 下時認知軌報數
棒式：effective_s 到達目標秒數 → 同樣流程（加碼 = 再 10 秒，條件看 body line 穩定度）
```
- 設定來源：`session.target_reps`／`session.target_hold_s`／`session.bonus`（由 runner 用 CLI 覆寫傳入，跟 V3 傳 `side_only_squat` 的方式一樣）。沒設 → 行為與 V3 完全相同（自由練習）。
- 自動結束：`SetSession` 發 `target_reached`／`set_complete` 事件 → `EngineService` 在 1 秒後設 `_stop`（讓最後一句語音播完）。
- **計數規則不變**：只看有效下（HALF_REP 等不算進目標）——這讓「目標」建立在 RepFSM 的嚴格判定上。

### 2.2 整場（`src/coach/web/plan_runner.py`）

```
［開始今天的訓練］→ 第 1 項第 1 組 → /live（架機 → 處方 → 計數 → 自動停）
→ /rest：大字倒數（rest_s）＋下一項預告（卡片縮圖、目標）＋［跳過休息］［結束今天］
→ 倒數結束自動開始下一組（仍會經過架機檢核：換動作要重新擺位）
→ 全部完成 → /session-summary（A3）
```
- runner 狀態存 `plans/run.json`（項目索引、組索引、每組 sid），**當機或重開也能接著做**（Robustness）。
- 休息頁顯示上一組的 C 解說摘要（「第 2 組有 1 下太淺」），讓休息時間有用。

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

### 3.5 新語音 cue（12/26 要合成）

`cue_count_3`、`cue_count_2`、`cue_count_1`（或「最後三下」）、`cue_target_hit`（完成！）、`cue_bonus_offer_5`、`cue_bonus_offer_3`、`cue_bonus_done`、`cue_bonus_stop`、`cue_rest_over`（準備下一項）、`cue_session_done`（今天的訓練完成）——各 zh_TW／en。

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
