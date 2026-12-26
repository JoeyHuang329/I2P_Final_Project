# 功能旗標登記（01 §10.5）

> 規則：沒有旗標的功能不准進 main；每個旗標記錄建立日與預定移除時機。第 9 週凍結前清一次。

| 旗標（config 路徑） | 預設 | 建立 | 用途 | 預定處置 |
|---|---|---|---|---|
| `perception.tier2.enabled` | false | W1 | 診斷層總開關 | 永久（laptop_demo 需要關） |
| `filtering.one_euro.enabled` | true | W1 | 消融 1 | 永久（消融用） |
| `filtering.l0_branch.enabled` | true | W1 | L0 延遲支線 | W4 有消費者後評估 |
| `geometry.mirror_display` | true | W1 | 顯示鏡像 | 永久 |
| `ui.show_raw` | false | W1 | 濾波前後疊圖 | W9 後移除或併入 debug 模式 |
| `perception.tier1.num_poses` | **1**（W3 起） | W2 | 2 = 偵測背景有人 + 鎖定主角；您確認背景無人 → 1 | Demo 現場背景會有人時改 2（先用 `tools/bench_infer.py` 量代價） |
| `source.camera.index` / `api` / `prefer_external` | auto / auto / false | W1 修正 | 內建鏡頭與 USB 自動備援 | 永久 |
| `setup.enabled` | true | W2 | 架機檢核（`--no-setup-check` 關閉） | 永久（除錯時關） |
| `recording.enabled` | true | W2 | 每次跑都錄（`--no-record` 關閉） | 永久；`replay` profile 預設關 |
| `recording.save_video` | true | W2 | 錄 `video.mp4` | 永久（只要骨架時可關，省磁碟） |
| `recording.ask_rir` | true | W2 | 結束時在終端機詢問 RIR | 永久 |
| `audio.enabled` | true | W3 | 反射軌語音（`--no-audio` 關：不出聲但事件照記） | 永久 |
| `audio.backend` | sounddevice | W3 | `null` = 不碰音效卡（headless 自動使用） | 永久 |
| `ui.flash_on_cue` | false | W3 | L0 提示時畫面閃白框（`--flash`；T3.6 高速攝影） | W9 量完最終延遲後保留為除錯旗標 |
| `engine.detectors.<CODE>.enabled` | PL_SAG: true | W3 | 每個偵測器可單獨關（消融、Demo 對照組） | 永久 |
| `engine.fsm.<ex>.posture_feature` | pushup: incline_deg | W3 | 姿勢閘門：身體不水平時不計數 | 永久 |

## v4 功能開關（`features.*`，T0.4 建立；2026-12-24）

> 打開方式：`uv run python -m coach.web --set features.<名稱>=true`。設計見 `docs/v4/E00`～`E06`。
> T0.4 只建立開關；對應功能由右欄的任務實作，做完之前打開或關閉都沒有效果（已實作：`phone_camera`、`live_explain`、`plan_runner`、`admin_skip`、`goal_chat`、`highlights`，以及下面 2026-12-26 那一段的全部）。

| 旗標 | 預設 | 任務 | 用途 |
|---|---|---|---|
| `features.phone_camera` | false | W1/W2 | 手機當鏡頭（W1 已實作）；iPhone 實測通過後改 true。關閉時 `/cam`、`/ws/cam`、`/models` 都不開放 |
| `features.live_explain` | true | C1 | 無效下的即時解說（已實作）；秒數與餘裕在 `ui.explain_*` |
| `features.plan_runner` | true | A1–A3 | 今天的菜單、自動停、休息倒數（A1、A2 已實作） |
| `features.goal_chat` | false | N8／L2 | 目標釐清對話（2026-12-26 改成預設關：還沒有真人測過） |
| `features.highlights` | false | N3／RV1 | 檢討影片（2026-12-26 改成預設關；取代 G1/G2） |
| `features.admin_skip` | true | SK1 | 即時頁的「管理員：跳過檢查」與「重新鎖定我」（已實作）；只開放本機 |
| `features.progress_curve` | true | E1 | 進步曲線 |
| `features.weekly_report` | false | W4 | 週報（已砍 2026-12-24，開關保留） |
| `features.goal_chat_llm_rephrase` | false | L2 | LLM 改寫回問句子（需要 `goal_chat`） |
| `features.vlm_review` | false | B1 | VLM 組後回顧（只送本機 Ollama） |
| `features.vlm_review_auto` | false | B1 | 每組結束自動回顧（需要 `vlm_review`） |
| `features.bonus_reps` | false | A4 | +5 加碼（需要 `plan_runner`） |
| `features.relay_boss` | false | D1 | 接力 Boss 戰（候補，尚未實作） |
| `features.gesture` | false | F1 | 手勢指令（已砍 2026-12-24，開關保留） |
| `features.senior_mode` | false | H1 | 長輩／無障礙模式（已砍 2026-12-24，開關保留） |

### 2026-12-26 夜間新增（全部預設關）

> **真人測過（2026-12-26）：下表除了 `google_login` 與 `cloud.enabled` 以外都通過。** 一次打開：`uv run python -m coach.web --profile demo`（`preview` 另外多了 Google 登入）。預設值維持關閉，讓基本版不受影響。

| 旗標 | 預設 | 任務 | 用途 |
|---|---|---|---|
| `features.phone_qr` | false | N4／W2 | 首頁與動作卡頁的 QR code（需要 phone_camera） |
| `features.phone_voice` | false | N7／PA1 | 提示由手機播放（需要 phone_camera 與 rooms：語音檔只在房間功能打開時對外開放） |
| `features.lazy_preview` | false | N5／HUB1 | 沒有人在看即時畫面時不畫預覽，省 CPU |
| `features.overtime` | false | N1／BX1 | 做到目標後可以繼續做（需要 plan_runner） |
| `features.standards` | false | N1／PG1 | 每位使用者、每張卡的標準值會自動調整 |
| `features.xp` | false | N2／XP1 | 經驗值與等級（需要 standards） |
| `features.players` | false | N5／HUB1 | 多位玩家，各有自己的引擎與紀錄 |
| `features.rooms` | false | N6／RM1 | 房間、輪流的接力 Boss／限時賽／耐久賽（需要 players） |
| `features.versus` | false | N7／RM2 | 同時對戰（需要 rooms） |
| `features.google_login` | false | N10／AU1 | Google 登入（需要 players；沒有設定 `auth.google_client_id` 或 `COACH_GOOGLE_CLIENT_ID` 時不出現） |
| `features.session_summary` | false | N12／A3 | 整場摘要（需要 plan_runner） |
| `cloud.enabled` | false | N11／DP1 | 雲端模式：沒有本機管理者。不是 `features.*`；只用 `--profile cloud` 打開（需要 players、phone_camera；不能和 rooms、highlights、admin_skip 一起） |
