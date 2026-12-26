# knowledge/

| 檔案 | 週 | 內容 | 讀取者 |
|---|---|---|---|
| `view_contract.yaml` | **W2（提前）** | 附錄 A §10 的視角合約表 + FSM 主訊號的可用視角 | `coach.engine.view_contract.ViewContract` |
| `cues/zh_TW.yaml`、`cues/en.yaml` | **W3** | 語音提示庫（94 句，反射軌 44 句）；來源 `A_knowledge_draft_en.md` §10–§11 | `coach.i18n`、`tools/synth_cues.py`、`coach.audio` |
| `goal_taxonomy.yaml` | v4 L1 | 想練的部位 → 回問 → 肌群；避開項目；不支援的肌群 | `coach.kb.taxonomy` |
| `exercises/*.yaml`、`targets.yaml` | W6 | 動作知識、處方目標 | — |

來源：`附錄A_知識庫與語音提示初稿.md`。

**FSM 閾值不放這裡**：`engine.fsm.<exercise>` 在 `config/defaults.yaml`，因為它們是「量測系統的參數」
（會被 T2.4 依個人擬合、每位受試者可覆寫），不是「運動科學知識」。W6 寫 `exercises/squat.yaml` 時，
附錄 A 的 `rom_gate` 請直接引用 config 的值，**不要在知識庫再寫一份**（兩份必然會分歧）。
