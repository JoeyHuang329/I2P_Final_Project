# A5 · V3 本機 AI：安裝流程、賽後分析、週計畫

> 對應檔案：`src/coach/web/ai_setup.py`（211 行）、`src/coach/web/coach_analysis.py`（354 行）、`src/coach/web/workout_plan.py`（289 行）、模板 `ai_setup.html`、`analysis.html`、`planner.html`、`static/planner.js`、`tools/check_model.py`、測試 `test_ai_setup.py`、`test_analysis.py`、`test_workout_plan.py`
> 跟 v1 決策 D20（「執行期不用任何語言模型」）的關係：V3 **放寬**了 D20，但完全守住我在 v2 分析文件 04 提的紅線——**AI 不進安全迴圈、不決定計數、不決定劑量，任何失敗都退回規則版**。

---

## 1. 架構一覽

```
                 ┌────────── 規則（Python，確定性）──────────┐      ┌──── 本機 Ollama（可選）────┐
賽後分析：  錄檔摘要 ─► report() ─► facts[] + options[{evidence, action}] ─► 選 1 個 priority + 寫 2 段文字
週計畫：    表單 ─► _layout() ─► 每天的槽位 × 每槽合格卡 ─► _dose() 組數/次數/休息 ─► 每槽選 1 張卡 + 寫理由
                                                                         ▲
                                     JSON schema（enum 限制）＋文字檢查 ─┘ 不合格 → 重試 1 次 → 退回規則版
```

- 通訊：`http.client` 直連 `127.0.0.1:11434`（Ollama 的 `/api/chat`、`/api/tags`、`/api/pull`），**不經網路、不用 SDK、沒有新依賴**。
- 模型：`gemma3:4b`（預設、"Gemma 3 4B"）與 `gpt-oss:20b`（"GPT-OSS 20B"）。
- 共用參數：`stream=False`、`keep_alive=0`（回應後立刻卸載模型）、`temperature=0.2`、`num_ctx=4096`、`format=<JSON schema>`（Ollama 的結構化輸出）；gpt-oss 用 `think="low"`。
- **互斥**：全域鎖 `coach_analysis.busy`——AI 推論中不能開始新的訓練/重播/校準（`start_without_analysis()`），訓練中也不能跑 AI。避免 GPU/CPU 搶資源讓即時計數變慢。
- 不送影像、不送姓名：只送結構化的數字與文字。

## 2. 首次設定：`ai_setup.py`

| 選項 | 行為 |
|---|---|
| Install Gemma 3 4B（推薦） | 確保 Ollama 在跑 → 下載 gemma3:4b |
| Install GPT-OSS 20B only | 下載 gpt-oss:20b |
| Install both | 兩個都下載 |
| Skip for now | 記住選擇，之後首頁還能再開 |

步驟（背景執行緒 `worker`）：
1. `ensure_server(allow_install=…)`：Ollama 服務已在 → 直接用；找得到 `ollama.exe`（PATH、`%LOCALAPPDATA%\Programs\Ollama`、`%ProgramFiles%\Ollama`）→ 以 `ollama serve` 啟動（`OLLAMA_HOST=127.0.0.1:11434`、`OLLAMA_NO_CLOUD=1`，脫離父行程）；**找不到且使用者同意** → `winget install --id Ollama.Ollama --exact …`（最多等 20 分鐘）。
2. `pull_model()`：串流 `/api/pull`，首頁進度列顯示「x.xx / y.yy GB（已知的層）」。
3. 選擇存在資料夾的 `ai_setup_v3.json`；之後啟動會自動啟動服務（不重新下載）。

README 的提醒：兩個模型加安裝約需 **30 GB 磁碟**；**GPT-OSS 20B 在 16 GB RAM 的電腦可能不夠**。

## 3. 賽後分析：`coach_analysis.py`

### 3.1 規則部分 `report(s, prior)`

輸入：本組摘要 `s`（從記憶體或錄檔 `meta.json` + `events.jsonl` 讀）、`prior` = 最多 3 組「同一 subject_id、同動作、同變化、同視角、同 condition、同慢離心設定、同深蹲模式」的歷史組。

產出兩樣東西：

**facts（事實句）**，例如：
- 「8 of 10 reps accepted (80%).」「Acceptance 80% vs 65% across 2 earlier matching set(s).」
- 「Median accepted rep time 2.31 s.」「Median minimum knee angle across accepted reps was 92°.」
- 棒式：「34.0 of 40.0 seconds counted toward the hold.」
- Boss 戰、被中斷、合成/重播資料都會有一句說明

**options（證據 → 建議）**，有優先序：
| 優先 | 來源 | 例 |
|---|---|---|
| 0 | `LOST_TRACKING`、pose 偵測率 < 80% | 「讓手腳一直在畫面內」 |
| 1 | 無效原因（HALF_REP、TOO_FAST、BOUNCING、TIMEOUT）、棒式中斷 | HALF_REP → 該動作的 `RANGE_CUES`（「彎曲到卡片上舒適的深度…不要硬壓」） |
| 2 | 安全偵測（PU_SAG、SQ_VALGUS、PL_SAG）、旋鈕不符（rom、tempo、width） | 「在重播中檢查肩髖是否一起移動」 |
| 3 | 前 3 下 vs 後 3 下時間差 ≥ 20% | 「比較第一下與最後一下」（**明說不能證明疲勞**） |
| 4 | 開頭 3 下 vs 結尾 3 下有效數差 ≥ 2 | 「試著用跟開始時一樣的控制完成」 |

所有建議文字都是預先寫好的 `TIPS`／`RANGE_CUES`（「vetted cues」），AI 不能發明新指示。

### 3.2 AI 部分 `_choose()`

- Schema：`{priority: enum[0..n-1], analysis: 30–600 字元, next_set: 20–400 字元}`，`additionalProperties: false`。
- System prompt 重點：選一個優先項（追蹤差優先、其次重複出現的無效原因；「前後差異小不代表疲勞」）；analysis 2–3 句、可以肯定做得好的地方；next_set **只能用提供的 vetted cues**；不得發明角度、數字、傷害、疲勞、肌肉、目標、次數、時程、健康宣稱；不得叫人忍痛或硬壓幅度；若是合成/重播資料要明說。
- `_validate_response()`：被截斷（`done_reason == length`）→ 拒；欄位不對、priority 不在範圍 → 拒；文字太短/太長、JSON 欄位名漏進文字、句子沒結束（以 and/or/but… 結尾）、出現 "push through pain／ignore pain／force yourself／guaranteed safe"、兩段一模一樣 → 拒。
- 被拒 → 換更嚴格的 prompt 重試一次；再失敗 → 「Rule-based tips · AI could not produce a complete review after two attempts.」

### 3.3 介面流程（`analysis.html`，嵌在結算頁）

使用者按「Gemma 3 4B」或「GPT-OSS 20B」→ 先送 `X-Coach-Preview: 1` 立刻拿到規則版預覽 → 再送正式請求（前端最多等 510 秒）→ 顯示「Workout analysis」「Focus for your next set」「Measured results」「Evidence behind your focus」。**不會自動啟動 AI**。

API：`POST /api/coach-analysis/{sid}?model=…`，必須帶 `X-Coach-Review: 1` 且非 cross-site（防 CSRF）。

## 4. 週計畫：`workout_plan.py`（V3.2）

### 4.1 表單（`PlanRequest`，`extra='forbid'`）

| 欄位 | 選項 |
|---|---|
| goal | balanced（全身體能）／strength（徒手肌力）／conditioning（低衝擊體能） |
| level | beginner／regular |
| days | 2（週一、週四）或 3（週一、週三、週六） |
| minutes | 15／20／30 |
| mat、chair | 有沒有墊子、椅子（牆一律算有） |
| model、use_ai | 選模型、是否用 AI |
| sid | 可選：參考某一組已完成的**鏡頭**訓練（合成/重播/被中斷的不算） |

### 4.2 規則部分

- **槽位 `_slots()`**：
  - balanced／strength：深蹲、伏地挺身、核心（偶數天棒式、奇數天抬腿；strength 一律棒式）；30 分鐘再加一個（strength 加抬腿，其他加開合跳）
  - conditioning：開合跳、深蹲、伏地挺身；30 分鐘再加（regular 波比跳、beginner 棒式）
- **合格卡 `_eligible()`**：同家族、`mvp`、難度 ≤ 2（beginner）或 ≤ 3（regular）、器材在可用範圍；開合跳只允許 `jj_step`、波比跳只允許 `bu_no_jump`（低衝擊）。若參考的那組有效率 < 70%（且不是因為跟丟）→ 只留該家族**最簡單**的卡。
- **劑量 `_dose()`（AI 永遠碰不到）**：15 分鐘 1 組、其他 2 組；棒式 10 s（beginner）／15 s；波比跳 3 下；開合跳 8／10 下；其他 5／8 下。休息 90 s（beginner）／60 s。
- 規則版選卡 `_selection()`：regular 優先選 `axis: base` 的卡，beginner 選第一張（最簡單）。

### 4.3 AI 部分

- Schema 動態產生：`overview` + 每一天 `{slot_1: enum[合格卡 ID], …, reason}`。**模型只能從 enum 裡選**。
- Prompt：用指定語言（繁中或英文）寫說明；不得指定任何數字、劑量、額外動作、飲食、減重、醫療宣稱、忍痛；完整短句；只回 schema。
- `_prose()` 檢查：長度、句尾標點、不得含數字或括號、不得含 JSON 鍵名、不得含 "push through pain／calories／lose weight／diagnos…"。
- 重試一次 → 仍失敗、Ollama 沒開、正在訓練、AI 設定中 → 回傳規則版並在 `mode` 說明原因（皆有雙語文字 `planner.mode.*`）。

### 4.4 輸出與介面

`planner.html` + `planner.js`：先顯示規則版，再換成 AI 版；可點動作開啟卡片頁、手動開始一組；可下載純文字計畫。頁面註明：**計畫是建議，不是醫療評估、也不是自動漸進處方**。
API：`POST /api/workout-plan`，必須帶 `X-Coach-Plan: 1`。

**沒有做的**：計畫不存檔、不會依結果自動升降級（沒有雙重漸進）、不會自動帶使用者一項接一項做完、沒有「目標次數到了自動停」或「+5 加碼」（這些是我 11/24 v2 計畫的 M4／M5／S1）。→ **v4 的 A1–A4 實作（E05）**。

## 5. 測試（全部不打真的模型）

| 檔案 | 重點 |
|---|---|
| `test_ai_setup.py`（10） | 只裝 Gemma、舊選項只提示不安裝、略過會記住且不自動啟動、「兩個都裝」只下載缺的、失敗可重試、服務模式絕不安裝或下載、串流進度、串流中斷、拒絕壞選項與重複啟動、API 安全標頭 |
| `test_analysis.py`（~20） | 選擇與預設模型、規則報告的優先序與去重、危險文字退回、未完成句/漏 JSON 退回、截斷時重新生成、模型不在時不重試、未知模型、分析中不能開始訓練、逾時、棒式、空資料、預覽、忙碌、讀錄檔、節奏；另有「安裝模型不會觸發推論」 |
| `test_workout_plan.py`（8） | 目錄約束的計畫、路由與靜態檔、預覽絕不呼叫模型、Ollama 計畫與重試、拒絕無效輸出、不可用或忙碌時退回、只採用鏡頭訓練當證據、規則版在地化 |

`tools/check_model.py <model>`：用一組假資料實測已安裝的模型，印出回應時間與文字。

## 6. 我的評價

**做得好的**：這正是「LLM 當介面，不當大腦」的教科書做法——enum 限制選擇、劑量在規則、雙層驗證、明確退路、資源互斥、`keep_alive=0`。可以直接拿去報告與 Demo 講。

**要注意的**：
1. **賽後分析與 insights 只有英文**（→ v4 K1 修正）：`TIPS`、facts、prompt、`analysis.html`、`insights.html` 都是寫死的英文，prompt 也沒指定語言。在中文模式下 AI 分析仍是英文。（週計畫有做雙語。）
2. **GPT-OSS 20B 對 8 GB VRAM 太大**：權重本身就遠超 8 GB，Ollama 會大量放到 CPU/RAM，回應很慢。Demo 用 Gemma 3 4B。
3. 首次推論要載入模型（`keep_alive=0` 代表每次都重新載入），**Demo 前先用 `tools/check_model.py gemma3:4b` 暖機並量時間**。
4. 本地模型下載需要網路，**Demo 前一天在家裝好**，不要依賴現場 Wi-Fi。
