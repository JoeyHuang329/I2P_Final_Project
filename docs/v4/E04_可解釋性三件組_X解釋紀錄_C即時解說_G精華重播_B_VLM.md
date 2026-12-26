# E04 · 可解釋性三件組：X 解釋紀錄 → C 即時解說 → G 精華重播 → B VLM 回顧

> 任務：X1、C1、G1、G2、B1。
> 主軸：**「為什麼這下不算」要能被看見、被重播、被第二種方法交叉確認。** 這是 Mentor 稱讚的 RepFSM 往前一步——從「嚴格」走到「嚴格而且說得出理由」。
> 共同地基是 X1：每一下都產生一份結構化的解釋紀錄，C、G、B（以及 V 驗證、AI 分析、insights）全部讀它。

---

## 1. X1：`RepExplanation`（`src/coach/engine/explain.py`）

### 1.1 什麼時候產生

`RepFSM._close()`、`BurpeeFSM._finish()` 產生 `RepResult` 之後，`SetSession` 呼叫 `explain(rep, fsm_cfg, detections)`（門檻與訊號都在 `fsm_cfg` 裡，已含變化卡覆寫），把結果放進 rep 事件的 `explain` 欄位（`events.jsonl` 自動保存；舊錄檔沒有這欄 → 重播時可重新計算）。

### 1.2 內容

```python
@dataclass
class Finding:
    code: str            # HALF_REP / BOUNCING / TOO_FAST / PU_SAG / … / LOST_TRACKING / TIMEOUT / BU_MISSING_JUMP …
    joint: str | None    # knee / elbow / hip / trunk / arms_legs / feet …（對應 MediaPipe 關節索引組）
    measured: float | None
    limit: float | None
    delta: float | None  # 差多少（帶正負號）
    unit: str            # "deg" / "s" / "score" / "ratio"
    t: float | None      # 發生的時間點（例如最低點 t_min）
    key_ts: tuple[float, ...]  # 給 G 與 B 用的關鍵時間點
    text_key: str        # i18n 鍵：explain.HALF_REP.knee …

@dataclass
class RepExplanation:
    index: int
    valid: bool
    findings: list[Finding]
    signal: str          # knee_angle / elbow_angle / leg_raise_double / jack_standard / burpee_posture
```

### 1.3 規則（全部是現有判定的「說出來」，不新增判定）

| 原因 | FSM 的實際判定（`engine/fsm.py::_close`） | 解說 |
|---|---|---|
| HALF_REP | 沒有到達 `bottom_enter` | `measured = rom_min`、`limit = bottom_enter`、`delta = rom_min − bottom_enter`；joint 依訊號（`knee_angle`→膝、`elbow_angle`→肘、`leg_raise_*`→髖、`jack_*`→「手腳張開程度」） |
| BOUNCING | `ecc_s < min_ecc_s`（下降太快） | `measured = ecc_s`、`limit = min_ecc_s`，單位秒 |
| TOO_FAST | `con_s < min_con_s`（上升太快） | 同上用 `con_s` |
| 偵測器（PU_SAG、PL_SAG、SQ_VALGUS） | 這一下期間觸發 | 取觸發時的訊號值與門檻（偵測器 `Detection` 已帶值）；joint = trunk 或 knees |
| LOST_TRACKING | 沒有骨架、必要關節看不到超過 `max_gap_s`，或主角鎖定暫停 | 最看不清楚的關節與可見度；附 `tracking_status`（ambiguous／lost…） |
| 姿勢條件碼（`POSTURE_CODES`：KNEE_BENT、LEG_NOT_DOWN…、OUT_OF_POSITION） | 看得到人，但姿勢條件不符超過 `max_gap_s` | 特徵層回報的值與門檻（`features/core.py` 的 `Missing`）；一段中斷混了幾種原因時取佔時間最多的，值取中位數 |
| TIMEOUT | 超過 `max_rep_s` | `measured = t_end − t_start` |
| 波比跳 | `BurpeeFSM` 在哪個階段結束 | 「少了：跳躍／伏地挺身／回到站姿」 |
| 有效下 | — | 仍記錄 `rom_min` 與門檻的**餘裕**（給 V 驗證與進步曲線用） |

### 1.4 測試

`tests/test_explain.py`：每種原因各一個構造好的 `RepResult`；合成資料跑一組含半程的深蹲，確認 `delta` 與 `rom_min − bottom_enter` 相同。

---

## 2. C1：「為什麼這下不算」即時解說

### 2.1 解說卡

live 頁（筆電）蓋在預覽上緣；`/cam`（手機）在按鈕列上方。版面與程式共用 `_explain.html`、`explain.js`、`explain.css`：

```
┌──────────────────────────────────────────────┐
│  112°   第 4 下不算                            │
│         這一下膝角最低 112°，需要 95° 以下       │
│         ▓▓▓▓▓▓▓▓▓▓▓░░░░  ← 幅度做到幾成          │
└──────────────────────────────────────────────┘
```
- **資料**：每次 `tick` 事件帶 `card`（沒有就是 `null`），卡片出現、收掉的那一刻不等 5 Hz 立刻送。筆電走 SSE，**手機走 `/ws/cam`**（Quick Tunnel 不支援 SSE）。前端只畫，不判斷。
- **內容來自 X1 的 `explain`**，不只 HALF_REP：姿勢條件類（膝沒打直、另一腳沒放低…）、偵測器、節奏、波比跳缺階段都有卡。
- **一次只講一個原因**（`engine/explain.py::primary`）：沒量完 → 安全偵測器 → 幅度 → 逾時 → 節奏。
- **大字**：使用者離螢幕 2–3 公尺。角度、秒數、百分比用數字；像素、開合跳追蹤值、軀幹長比例使用者看不懂，改用文字。
- **追蹤中斷不顯示任何角度**，只說哪個關節看不到；rep 事件的 `rom` 在沒量完時是 `null`。
- **計時用來源時間戳**：最多 `ui.explain_card_s`（4 秒），**下一下開始就收掉**。由 `SetSession.shown_explanation()` 決定，重播時結果相同。
- 有效下只有一小行「✓ 餘裕 6°」，`ui.explain_margin: false` 可關。總開關 `features.live_explain`。

### 2.2 骨架疊圖（`app/overlay.py::draw_explanation`、手機 `cam.js::draw`）

無效下結束後 `ui.explain_joint_s`（2 秒）內：
- 相關肢段畫**紅色粗線**（例：髖–膝–踝），筆電畫面在關節旁寫「這一下最低 112°」。
- **不畫角度弧**：這時人已經回到起始姿勢，在目前的關節上畫 112° 會和畫面矛盾。
- 文字在鏡像之後才畫；手機的文字都在 `#stage` 外面，自拍鏡頭的鏡像不會把字翻過來。
- 手機鏡頭沒有影像時，筆電畫在深色底上；看不到人時文字放在畫面中上方。
- 要標哪些肢段由引擎決定（`card.edges`），手機不另存一份對照表。

### 2.3 語音

不新增語音（避免太吵）；既有的認知軌提示（例如 `cue_sq_shallow`）照舊。

### 2.4 驗收

合成資料（`squat_depths=[1.0,0.45,1.0]`）：第 2 下出現解說卡、delta 正確；中英切換；不影響 FPS（overlay 只在 2 秒內多畫幾條線）。

---

> **12/26 04:30**：精華重播（G1、G2）併入檢討影片，以 **E13 §1** 為準。

## 3. G1／G2：組後精華重播

### 3.1 內容

結算頁新增「精華重播」區塊：
- 自動列出**所有無效下**＋**最好的一下有效下**（餘裕最大的）。
- 每下一個播放器（**重用 V3 `insights.html` 的 canvas 鬼影播放器**）：
  - 骨架動畫（只用 `tier1.npz` 骨架，**不用影像**——隱私、檔案小、評審看得懂）
  - 標註層：相關關節紅色、角度數字跟著時間變、在最低點暫停 0.5 秒並顯示 X1 的解說文字
  - 下方小圖：訊號曲線（例如膝角 vs 時間）＋門檻線（`bottom_enter`、`top_enter`）＋這一下最低點的紅點
  - 可切換「與參考有效下並排」（insights 已有 medoid 參考）
- 播放控制：播放/暫停、0.5×、拖動條。

### 3.2 資料

新 API `GET /api/highlights/{sid}` → `{reps:[{index, valid, explain, clip:[48×12×2], signal:[(t,v)…], thresholds:{…}}], reference:{…}}`；`clip` 用 `recording/insights.py::trajectory()`（已處理遮擋與正規化），`signal` 從 `tier1.npz` 重算該卡的 FSM 訊號（或在錄檔時把訊號一起存——**建議存**：recorder 每幀多存一個 float，成本極低）。

### 3.3 G2 匯出 GIF

`GET /api/highlights/{sid}.gif`：伺服器用 **Pillow**（已是依賴）把每段 48 幀畫成 480×360 的 GIF（白底、紅色標註、底部字幕），全部串接；上限 5 MB。中文字型用既有的 `app/text.py`（W3 已處理 Pillow 畫中文）。

### 3.4 驗收

- 一組 5 下（2 下無效）→ 精華 3 段；每段可播、標註正確、GIF 可下載。
- 遮擋嚴重的那一下 → 顯示「這一下畫面不夠清楚，無法重播」（`trajectory()` 回傳 None）。

---

## 4. B1：VLM 組後回顧（實驗性，預設關閉）

### 4.1 為什麼做、怎麼定位

骨架有盲點：頭頸位置（MediaPipe 只有臉部幾個點）、聳肩的細微程度、腳跟是否離地、手掌位置、衣服遮住的軀幹。**Gemma 3 4B 本身能看圖**（同一個已安裝的模型，不用多下載）。
定位：**組後、第二意見、與骨架偵測交叉比對**——不是即時、不是裁判、不影響計數。

### 4.2 流程

```
一組結束（使用者按「VLM 回顧」，或 features.vlm_review_auto）
  │ ① 選關鍵幀：最多 4 下（無效優先），每下取 X1 的 t_min（最低點）
  │ ② 從本組錄影取對應影格（recording.save_video 預設 true；video_idx 對齊）
  │ ③ 依骨架外框裁切（多留 15% 邊）、縮到最長邊 512 px、JPEG；**不存新檔，只在記憶體**
  ▼
Ollama /api/chat，model gemma3:4b，images=[base64…]，format=<schema>，keep_alive=0
  │ schema：每張圖 → observations: [{code: enum, visible: bool, confidence: low|medium|high}]
  ▼
④ 驗證（enum、張數、confidence）→ 對應到預先寫好的雙語說明與建議（knowledge/vlm_observations.yaml）
⑤ 與骨架結果交叉比對 → 顯示
```

### 4.3 觀察清單（enum，`knowledge/vlm_observations.yaml`）

| 動作 | code | 中文 | 骨架能看到嗎 |
|---|---|---|---|
| 共通 | `head_forward` | 頭往前伸／低頭 | 部分 |
| 共通 | `shoulder_shrug` | 聳肩 | 部分 |
| 共通 | `out_of_frame` | 身體部分出畫面 | 是 |
| 共通 | `poor_lighting` | 光線太暗／背光 | 部分 |
| 伏地挺身 | `hips_sag`／`hips_high` | 腰塌／屁股太高 | 是（PU_SAG） |
| 伏地挺身 | `hands_forward` | 手撐得太前面 | 部分 |
| 深蹲 | `heel_lift` | 腳跟離地 | 很難 |
| 深蹲 | `knees_in` | 膝蓋內夾 | 正面才可以（SQ_VALGUS） |
| 深蹲 | `excess_lean` | 上身過度前傾 | 是 |
| 棒式 | `hips_sag`／`hips_high`、`head_drop` | | 是／部分 |
| 抬腿 | `lower_back_lift` | 下背離地 | 很難 |
| 任何 | `none_visible` | 看不出問題 | — |

Prompt 重點：「只回報圖中**清楚可見**的項目；看不清楚就 `visible: false`；不要推測疼痛、受傷或疲勞；不要給數字」。

### 4.4 交叉比對表（結算頁）

| 項目 | 骨架（規則） | VLM | 結論 |
|---|---|---|---|
| 腰塌 | 第 3 下觸發 PU_SAG（14° > 10°） | 第 3 張：hips_sag（高） | **一致** |
| 頭往前伸 | （骨架不判斷） | 第 1、3 張：head_forward（中） | 只有 VLM 看到 → 「請在重播中確認」 |
| 膝內夾 | 側面不判斷（視角合約） | 看不清楚 | — |

「一致」與「只有某一方看到」分開呈現，是可解釋性的核心：**兩個獨立方法互相檢驗**，而且清楚標出誰看到了什麼。

### 4.5 防護

- 旗標 `features.vlm_review` 預設 **false**；Demo 時手動開。
- 共用 V3 的 `coach_analysis.busy` 鎖（訓練中不跑 VLM）。
- 影像只送本機 `127.0.0.1:11434`；畫面顯示「影像只在本機處理」。
- 回應驗證失敗 → 重試一次 → 顯示「VLM 無法給出可靠的觀察」，不顯示任何猜測。
- 回應時間（4 張圖）需實測；先在 `tools/check_model.py` 加 `--vision` 模式量。

### 4.6 驗收

- 合成資料（沒有影像）→ 按鈕灰掉並說明原因。
- 真人一組伏地挺身故意塌腰 → 交叉比對至少顯示一項「一致」（若 VLM 沒看到，也要能誠實顯示「不一致」）。
- 測試用錄製好的 Ollama 回應（`tests/test_vlm_review.py`）：正常、enum 外、截斷、空。

---

## 5. 這三件組如何串成 Demo 的 60 秒

1. 做一下半程深蹲 → **畫面立刻**：「這一下膝角最低 112°，還差 17°」＋腿部標紅（C）
2. 結算頁 → 精華重播：那一下慢動作，最低點暫停、曲線沒碰到門檻線（G）
3. 按「VLM 回顧」→ 「腰塌：骨架與 VLM 一致；頭往前伸：只有 VLM 看到」（B）

講稿一句：「我們的系統不只說不算，還說得出差幾度、讓你看到哪一刻、並且用第二種方法交叉確認。」
