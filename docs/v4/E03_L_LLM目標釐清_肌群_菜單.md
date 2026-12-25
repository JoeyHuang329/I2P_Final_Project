# E03 · L：LLM 目標釐清 → 肌群 → 推薦動作 → 健身菜單

> 任務：L1（目標分類表）、L2（`/coach-chat`）、L3（測試）。接 A（課表執行）。
> 設計原則沿用 V3 已驗證的模式（A5）：**LLM 只負責「聽懂」與「說話」；選卡、組數、次數、休息由規則決定**；任何失敗都有不需要 LLM 的退路。

---

## 1. 使用者會說什麼、系統怎麼回

| 使用者 | 系統 |
|---|---|
| 「我想練腹部」 | 「腹部有兩個方向：**正面的腹直肌**（像捲腹的感覺）、**側面的腹斜肌**（腰兩側）。您想練哪個？」［腹直肌］［腹斜肌］［兩個都要］ |
| 「手臂跟腿都想練，20 分鐘」 | 「手臂部分，我們的動作主要練到**手臂後側（三頭）與前肩**；**二頭肌**目前沒有不用器材、鏡頭也判斷得了的動作。腿想偏重哪裡？」［大腿前側］［臀部］［大腿內側］［都要］ |
| 「我膝蓋不太舒服，想練胸」 | 「好，會避開深蹲與跳躍類。」→ 直接排菜單（無需回問） |
| 「隨便練一下」 | 全身菜單（無需回問） |

## 2. 流程

```
自由文字
  │ ① 抽取（LLM，schema 限制；退路：關鍵字表）
  ▼
Intent{regions[], muscles[], minutes?, days?, level?, avoid[], equipment[]}
  │ ② 規則：查 goal_taxonomy.yaml，是否有「模稜兩可的部位」
  ├─ 是 → 回問（問題文字來自表；LLM 可選擇改寫得更自然）＋按鈕選項 → 回到 ②
  └─ 否
  ▼
③ 規則選卡：卡片的 primary 肌群 ∩ 目標肌群，排除 avoid、器材不符、難度超過等級
  │   覆蓋不到的肌群 → 誠實說明＋最接近的替代
  ▼
④ 規則劑量：沿用 V3 `workout_plan._dose()`（組數、次數、秒數、休息）
  ▼
⑤ 說明（LLM 可選，沿用 V3 `_prose` 驗證器）→ 菜單卡片
  ▼
［設為今天的訓練］→ A（E05）
```

## 3. L1：`knowledge/goal_taxonomy.yaml`

> 已實作（2026-12-24）。以 YAML 檔為準；下面是當初的草稿。讀取：`coach.kb.taxonomy.load_taxonomy()`；一致性測試：`tests/test_goal_taxonomy.py`。與草稿的差異：
> - 肩膀選項只有 `front_delts`：沒有卡以 `deltoids` 為主要肌群。
> - 「背」的替代是 `sq_std`、`pl_side`：知識包裡 `pl_std` 沒有標下背。
> - 腿多了髖外側、小腿、髖屈肌，讓每個有卡的肌群都選得到。
> - 選項也有 `keywords`：直接說「三頭」就不必再回問。
> - 避開項目的關鍵字要**先於**部位比對。手腕沒有 `prefer`，只排除伏地挺身與波比跳。
> - 膝蓋不舒服時，腿只剩髖外側（`pl_side`）與髖屈肌（抬腿）可選；L2 要照實說明，不能硬排深蹲。

```yaml
schema_ver: 1
regions:
  core:
    zh_TW: 腹部／核心
    en: Abs / core
    keywords: {zh_TW: [腹, 肚子, 核心, 腰, 六塊肌, 馬甲線], en: [abs, core, belly, stomach, waist]}
    clarify:
      question: {zh_TW: "腹部有兩個方向，想練哪個？", en: "Which part of your core?"}
      options:
        - {id: abs,      zh_TW: "正面的腹直肌", en: "Front (rectus abdominis)", muscles: [abs]}
        - {id: obliques, zh_TW: "側面的腹斜肌", en: "Sides (obliques)",         muscles: [obliques]}
        - {id: both,     zh_TW: "兩個都要",     en: "Both",                     muscles: [abs, obliques]}
  arms:
    keywords: {zh_TW: [手臂, 手, 蝴蝶袖, 二頭, 三頭], en: [arm, arms, biceps, triceps]}
    clarify:
      options:
        - {id: triceps, muscles: [triceps], zh_TW: "手臂後側（三頭）", en: "Back of the arm (triceps)"}
        - {id: shoulders, muscles: [front_delts, deltoids], zh_TW: "肩膀前側", en: "Front of the shoulder"}
        - {id: biceps, muscles: [biceps], zh_TW: "手臂前側（二頭）", en: "Front of the arm (biceps)",
           unsupported: {zh_TW: "目前沒有不用器材、鏡頭也能判斷的二頭肌動作", en: "…"}}
  legs:      # quads / glutes / adductors / hamstrings / calves
  chest:     # 不需回問 → [chest]
  back:      # upper_back、lower_back：目前不支援 → 誠實說明，建議 pl_std / sq_std（下背次要）
  full_body: # 不需回問
avoid:
  knee:  {keywords: {zh_TW: [膝蓋痛, 膝蓋不舒服], en: [knee pain]}, exclude_exercises: [squat, burpee, jack]}
  wrist: {keywords: {zh_TW: [手腕], en: [wrist]}, exclude_exercises: [pushup, burpee], prefer: [pl_knee]}
  jump:  {keywords: {zh_TW: [不要跳, 樓下, 安靜], en: [no jumping, quiet]}, exclude_cards: [bu_std, bu_pushup, jj_std, jj_cross]}
```

目前卡片的主要肌群覆蓋（從知識包整理；L1 要寫成自動檢查的測試）：

| 肌群 | 主要（primary）的卡 | 狀態 |
|---|---|---|
| chest、triceps、front_delts | 伏地挺身 5 張 | ✓ |
| quads、glutes | 深蹲 4 張、波比跳（quads） | ✓ |
| adductors | `sq_wide` | ✓ |
| abs | `pl_knee`、`pl_std`、`pl_long` | ✓ |
| obliques | `pl_side`、`pl_std` | ✓ |
| abductors | `pl_side`、`jj_step` | ✓ |
| hip_flexors | 抬腿 3 張 | ✓ |
| calves | `jj_std`、`jj_cross` | ✓（開合跳的主要肌群標小腿，可再審） |
| hamstrings | 只有 `pl_leglift`（**V3 沒有這張卡**，在遺失的階段 1–2） | ✗ → 見 §7 |
| biceps、upper_back、lower_back | 無 | ✗ 誠實說明 |

> **12/26 追加**：選卡必須套用 `web.plan_exclude`（E10 §5）。套用後 `hip_flexors` 與 `abductors` 的部分選項會沒有卡，要用「這個動作還在驗證中」誠實說明，並給最接近的替代。

## 4. L2：LLM 的兩個呼叫

**呼叫 ①（抽取）** — Ollama `gemma3:4b`，`format=<schema>`：
```json
{"regions": ["core","legs"], "muscles": [], "minutes": 20, "days": null,
 "level": null, "avoid": ["knee"], "equipment": ["chair"], "note": "使用者提到膝蓋不舒服"}
```
- `regions`、`muscles`、`avoid`、`equipment` 都是 **enum**（從 taxonomy 與 muscles.yaml 動態產生）——LLM 不可能說出我們沒有的部位。
- 驗證失敗 → 重試一次 → **退路：關鍵字比對**（taxonomy 的 `keywords`）。沒有 Ollama 時直接走退路，整個流程照樣能用（Demo 與評審抽考的保險）。

**呼叫 ②（說明，選用）**：把規則產生的菜單與 `why` 清單交給 LLM 改寫 2–3 句；沿用 V3 `workout_plan._prose()` 的檢查（不得含數字、醫療宣稱、「忍痛」等）；**輸出語言跟著 UI**。

回問的問題文字預設用 taxonomy 裡寫好的（雙語、確定性）；`features.goal_chat_llm_rephrase: true` 時才讓 LLM 改寫。

## 5. 介面

- `/coach-chat`：聊天泡泡；系統訊息下方出現**按鈕選項**（不用打字就能回答——評審好操作）。
- 最後一則是「菜單卡」：每項的卡片縮圖、組數×次數、休息、為什麼選它；按鈕［開始］［換一張］［存成本週計畫］。
- 首頁加入口：「告訴教練你想練什麼」。
- 對話只存在記憶體與本機資料夾（`data/chats/`），不上雲。

## 6. L3：測試

| 測試 | 內容 |
|---|---|
| taxonomy 一致性 | 每個 option 的 muscles 都在 `muscles.yaml`；每個支援的肌群至少一張 primary 卡；unsupported 的確實沒有卡 |
| 關鍵字退路 | 「我想練腹部」→ 回問；「手臂跟腿」→ 回問兩次；「膝蓋痛想練胸」→ 不回問、無深蹲 |
| LLM 抽取 | 錄製好的回應：正常、enum 外的值、截斷、空 → 重試與退路 |
| 菜單 | 選卡只來自目錄；劑量等於 `_dose()`；avoid 生效 |
| 雙語 | 中英各跑一次 |

## 7. 延伸（時間夠）

- **補回 `pl_leglift`、`pu_decline`、`sq_narrow` 三張卡**（階段 1–2 遺失的）：知識包內容（肌群、說明）**還在 `vanilla_v0.yaml` 裡**，只缺 catalog 區塊、`body_line_support_deg` 特徵、人偶。補回後 hamstrings 有卡可推薦。估 1.5 h。
- 「不支援」的請求記錄到 `data/requests.jsonl` → 歷史頁顯示「大家想練但我們還沒有的」→ 產品路線圖的依據（報告可用）。
