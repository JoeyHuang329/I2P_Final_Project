# A6 · V3：Boss 戰、Workout insights、引擎穩定性與其他變更

> 對應檔案：`src/coach/app/battle.py`、模板 `_battle.html`、`_kiln.html`、`static/battle.{js,css}`；`src/coach/recording/insights.py`（245 行）、`web/insights_routes.py`、`templates/insights.html`；`app/engine_service.py`、`source/{camera,replay}.py`、`recording/{recorder,session_io}.py`、`app/health.py`、`web/app.py`、`web/routes.py`、`catalog.py`、`core/config.py`、`eval/replay.py`
> 測試：`test_battle.py`（3）、`test_insights.py`（7）、`test_squat_desktop.py`（2）、`test_engine_service.py`（+31 行）、`test_recorder.py`（+17）、`test_web.py`（+31）

---

## 1. Boss 戰（Kiln／熔爐巨人）

> **12/26 改版（v4 BO1，docs/v4/E10 §4）**：下面是 V3 的原始規則。現在打倒一隻就接下一級（Lv 5 之後重複 Lv 5），連擊跨魔王累計，開始的等級可以選，血量係數在 `config/defaults.yaml` 的 `battle:`；`snapshot()` 多了 `start_level`、`stage`、`defeated`、`total_damage`。傷害只來自有效動作，這點沒變。

### 1.1 規則（`battle.py`，51 行）

| 項目 | 規則 |
|---|---|
| 等級 | = 卡片難度 1–5（從卡片自動帶入） |
| HP | 40 + 20 × 等級 → 60–140 |
| 計次動作 | 每個 **rep 事件**：有效 → 傷害 = 10 + min(10, 2×(連擊−1))，即 10、12、14…上限 20；無效 → 0 傷害、連擊歸零 |
| 棒式 | 以 HoldFSM 的**累積有效時間**計：每滿 3 秒算一擊有效；`hold_break` 事件 → 一擊無效（連擊歸零）。不用牆上時間、不用 UI 的四捨五入秒數 |
| 勝利 | HP 歸零後分數凍結；沒有倒數計時，隨時可停 |
| 記錄 | `snapshot()`：level、hp、max_hp、combo、best、hits、damage、events；寫進摘要 `summary["battle"]` |

**關鍵設計：只有引擎能造成傷害**（檔頭："Only the workout engine can award damage"）。也就是說 Boss 戰完全建立在 RepFSM 的嚴格判定上——半下、太快、彈震都打不到 Boss。這是很好的 Demo 故事：「嚴格計數 = 公平的遊戲裁判」。

### 1.2 接線

- `EngineService.start(…, battle_level)`：`/api/start` 的表單多了 `battle` 勾選框；重播時不能開 Boss 戰。
- 每幀 `self._battle.update(tick.events, hold_effective_s or None)`；每次 tick 訊息與 `/api/status` 都帶 `battle` 快照；結束時寫進摘要。
- 首頁對深蹲有一個「挑戰熔爐巨人／Take down Kiln」入口；任何卡片頁也可勾「Boss Battle」。
- `_kiln.html` 是手畫的 SVG 怪物；`battle.js`（27 行）更新血條與連擊；`_battle.html` 在 live 頁與結算頁共用。
- 賽後 AI 分析的 facts 會包含「Level n battle: x of y damage, best combo z.」
- 可以在 AI 模型下載中進行（`test_battle_during_model_download`）。

### 1.3 它不是什麼

它是**單人**對電腦，不是我在 v2 分析 01 提的「多人對戰（同鏡頭 A/B/C 或遠端房間）」。

## 2. Workout insights（訓練洞察）

### 2.1 資料來源

只讀 `data/sessions/<id>/` 下**已完成**的錄檔：`meta.json`（`status: complete`、`schema_ver: 1`）、`events.jsonl`（rep 事件）、`tier1.npz`（骨架）。**不重新開鏡頭、不解碼影片、不訓練模型、不上雲**。

### 2.2 歷史表 `history(root)` → 每組一列

日期、subject、動作、變化、視角、condition、嘗試/有效下數、有效率、棒式有效秒數、時長、**追蹤率**（有骨架的幀 ÷ 總幀數）、無效原因。前端可依 subject 與卡片篩選，並彙總成「每日進度」與四個統計卡（完成組數、有效下數、有效率、棒式秒數）。

### 2.3 每一下的軌跡 `trajectory(pose, rep)`

1. 取這一下 `t_start`–`t_end`（0.25–60 秒）內的 12 個關節（肩、肘、腕、髖、膝、踝 × 左右）。
2. **兩肩兩髖都要可見的幀 ≥ 80%**，否則放棄（"Reject heavily occluded clips instead of hallucinating missing movement"）。
3. 以髖中心為原點、除以軀幹長中位數 → 平移與縮放不變。
4. 每個關節：可見率 ≥ 80%、頭尾缺口 ≤ 0.2 秒、中間缺口 ≤ 0.25 秒才內插到 **48 個等相位取樣點**。
5. 有效格 < 70% → 放棄。

### 2.4 鬼影參考與偏差

- **參考 = 實際存在的一下**（不是平均出來的假姿勢）：從「同一 subject、同卡片、同視角、condition 為 normal、較早的」最多 5 組中，各取最多 6 個**有效**下，選 **medoid**（與其他所有人距離總和最小者）。
- 沒有歷史 → 用本組的有效下當參考，並註明「不是獨立的進步比較」。
- `distance(a, b)`：兩條軌跡共同有效格的 RMS 距離（軀幹長單位）。
- 前端畫布同時畫「這一下」與「鬼影」，有拖動條逐格看。
- 頁面明講：有效判定是引擎的結果、不是經驗證的動作正確性；參考不是專家認證的理想動作。

### 2.5 小問題

`analyze()` 的建議 `tips` 與整個 `insights.html` 都是寫死英文（標題寫「Workout insights / 訓練分析」，但內文英文）。

## 3. 引擎與資料的穩定性修正（多數在 V3.1）

| 位置 | 改動 | 解決的問題 |
|---|---|---|
| `EngineService._run` | 開來源、建管線、載校準、開音訊、建錄影器全部包 try；失敗時逐一關閉並把錄檔標成 `interrupted` | 啟動到一半失敗時鏡頭/錄檔被佔住 |
| 同上 | 壞掉的站立校準檔 → 警告後忽略 | 一個壞檔讓所有 Session 起不來 |
| 同上 | 例外時 `interrupted=True` 寫進摘要，且不發 `done` | 前端誤以為正常結束 |
| `_frames()` | 改成每個來源 try/finally 關閉；重試等待用 `self._stop.wait()`（可立即中止）；支援 deadline（校準模式有逾時） | 停止按鈕要等很久；校準卡死 |
| `CameraSource` | `read()` 丟例外視為失敗；**驅動卡住 5 秒沒回傳 → 結束迭代**，交給 EngineService 重試 | 某些 USB 鏡頭/驅動讓 UI 永遠卡住 |
| `ReplaySource` | 0 幀的錄檔直接報錯；影片 capture 一律 finally 釋放 | 壞錄檔、檔案被鎖 |
| `recorder` | 資料夾名 `日期_時分秒_微秒_UUID_…`；session id 也加微秒 | 同一秒開始兩組時互相覆蓋 |
| `session_io` | 0 幀錄檔不嘗試讀 | — |
| `health.check_assets` | 讀 manifest 失敗 → 視為 stale，不讓 `/health` 500 | — |
| `web/app.py` | 全站中介層：`sec-fetch-site: cross-site` → 403；非 GET 且 Origin 不同 → 403 | 別的網頁偷呼叫本機鏡頭 API（CSRF） |
| `/api/start` | 不接受任意 `replay` 路徑（只能走經驗證的重播端點） | 路徑注入 |

## 4. 深蹲預設改為「只用側面」

- `VariationSpec.for_setup(side_only_squat)`：雙腳平行的兩段式深蹲（`sq_chair`、`sq_std`、`sq_wide`；`sq_split` 本來就是側面）在 `side_only_squat=true` 時，**拿掉 `setup_view`（正面）與 K2 站距旋鈕**。
- `/api/start`：深蹲兩段式卡若**沒勾**「Check stance width first」，就自動加 `session.side_only_squat=true`。→ **網頁上預設不量站距**。
- 理由（`START_HERE.md`）：側面看不準腳距；少一次轉身，流程更順。
- 錄檔會記下 `side_only_squat`，重播與 `eval` 時照原設定重現（`test_replay_keeps_original_view`）；舊錄檔預設 false（保留舊行為）。
- **對 Demo 的影響**：想展示「處方迴圈量站距（K2）→ 轉身 → 側面計數」的兩段式深蹲（v1 視角合約的招牌設計），要記得**勾選那個框**。

## 5. 其他

- `catalog.py`：`two_stage` 屬性（`setup_view` 存在且不同於 `view`）。
- `web/routes.py`：Boss 戰參數、side_only、AI 互斥 `start_without_analysis()`；重播走白名單。
- `variation.html`：Boss Battle 與 stance check 勾選框；`home.html`：Kiln 入口與 AI 設定卡；`summary.html`：Boss 戰結果、AI 分析面板、「規劃下次訓練」按鈕。
- `base.html`：導覽列加 Workout insights、Workout planner。
- `START_HERE.md`：V3 的使用說明（安裝、原始碼啟動、深蹲設定、Boss 戰、本機 AI、週計畫、insights）。
- `.gitattributes`：安裝檔走 LFS。
