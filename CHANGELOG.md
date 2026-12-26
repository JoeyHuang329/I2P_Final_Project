# Changelog

All notable changes to this project. Versions follow `MAJOR.MINOR.PATCH`; every recording stores
`app_version` (`<version>+g<git sha>[.dirty]`) in its `meta.json`.

## [Unreleased] — 文件依 v4 重寫

- `README.md`、`README.zh-TW.md` 重寫：目前的功能、啟動方式、多人與手機、雲端、真人驗證結果與限制。舊版移到 `docs/legacy/README_until_V3*.md`。
- 新增 `docs/DEPLOYMENT.md`（Google 登入與 Cloud Run）與 `docs/README.md`（文件索引）；`START_HERE.md` 改成目前的操作。
- 更新問題紀錄、`docs/flags.md`、架構導覽與 `CLAUDE.md` 的狀態。
- 修正兩個測試：棒式「沒有撐起來」的說明刻意不寫數字；雲端「放棄的一組」測試改成等引擎啟動完成。產品程式沒有改。

## [Unreleased] — night-1226 凍結（tag `demo-freeze`）

**Demo 啟動：`uv run python -m coach.web --profile demo`。** 這個設定檔打開夜間的新功能，Google 登入除外；不加時和以前一樣，新功能都是關的。
從現在起只修會讓 Demo 出錯的問題。限制與問題見 `docs/v4/問題紀錄_coach.md`。

- 棒式：躺在地上不再計時（`engine.hold.plank.min_lift: 0.25`，肩膀要比手肘高）。**這一項在預設設定下也有效。** 用 7 段 `pl_std` 真人錄檔驗證；`pl_knee`、`pl_long` 沒有真人資料。
- 棒式的檢討影片多了「撐得最久的一段」。
- 房間：修好手機按「加入」出現 Forbidden；可以在房間裡新增玩家、從名單移除玩家（紀錄保留）；兩人同時對戰時分割畫面；房間關閉後手機會清空。
- 用手機的玩家，畫面上改成有厚度的人形。
- 聊天：聽得懂動作名稱；語言模型猜的部位會先問使用者。
- 訓練分析：按「分析」後捲到結果。
- 還沒驗證完的動作、墊子、椅子與 GPT-OSS 20B 標示「beta」。

## [Unreleased] — night-1226 N13：收尾

- `docs/v4/E18_早上測試清單.md`：狀態、要先做的事、實測步驟、決定與退回方法。`docs/flags.md`、E00 更新成目前狀態。
- 夜間的新功能（N1–N12）全部預設關閉；`--profile preview` 一次打開。

## [Unreleased] — night-1226 N12：整場摘要與雙語

- `features.session_summary`（A3，預設關）：整場做完的頁面列出每一項的目標與實際、嘗試次數、超標、不計的原因、標準值變化，並連到每一組的結算。
- 首頁的「本機 AI 設定」與「訓練分析」頁（`/insights`）現在兩種語言都完整；文字移到 `i18n`。安裝過程的訊息也會跟著語言。

## [Unreleased] — night-1226 N11：雲端模式與部署檔（只寫程式，沒有部署）

- `--profile cloud`（DP1，E15 §4）：沒有本機管理者，沒登入看不到任何人的資料；訪客或 Google 登入；每個人用自己裝置的鏡頭（只傳骨架）。
- 開始前先告知並同意；「帳號與我的資料」可以刪除全部資料；訪客資料 24 小時後刪除；登入與開始有每分鐘次數限制。
- `Dockerfile`、`.gcloudignore`、`tools/deploy_cloud.ps1`（先列出指令與收費項目，輸入 `yes` 才執行；`-Show`、`-Stop`、`-Delete`）。
- 雲端版沒有房間、檢討影片、跳過架機檢查。

## [Unreleased] — night-1226 N10：Google 登入（預設關）

- `features.google_login`（AU1，需要 `players`）與 `auth.google_client_id`（或環境變數 `COACH_GOOGLE_CLIENT_ID`）。登入後只有自己登入時看得到自己的紀錄；沒有設定 client ID 時畫面與原本相同。
- 只保存 Google 的 `sub` 與顯示名稱，不保存 email 與大頭照。登入狀態 7 天，伺服器只存雜湊，可以登出。
- 要從 `http://localhost:8765` 登入（Google 不接受 `127.0.0.1`）；Tunnel 上沒有登入。
- 新套件：`google-auth`、`requests`（驗證 Google 的簽章）。更新後要執行 `uv sync --locked --group tts`。

## [Unreleased] — night-1226 N9：架構導覽與改碼演練

- `docs/ARCHITECTURE_TOUR.md`（R1，英文）：一幀影像怎麼變成次數與提示、每個決定在哪個檔案、要改什麼去哪裡。
- `docs/CHANGE_DRILLS.md`（R2，英文）：10 題當場改程式的練習，每題都實際改過、證明過、還原過。
- `tools/drill_proof.py`：不需要鏡頭，印出改之前與改之後的數字。

## [Unreleased] — night-1226 N8：聊天排菜單（預設關）

- `features.goal_chat`（L2、L3）：`/coach-chat`「告訴教練你想練什麼」。聽出部位、要避開什麼、時間、程度與器材；說得不清楚就回問，最後排出菜單，可以換動作、調整、直接開始，或存成本週計畫。沒有 Ollama 也能完成。
- 選卡、組數、次數由規則決定，套用 `web.plan_exclude`；練不到的部位照實說明並給最接近的替代。胸悶、頭暈等狀況不排菜單，請使用者休息或就醫。
- `features.goal_chat_llm_rephrase`：本機模型改寫回問的句子，不合格就用原句。
- `knowledge/goal_taxonomy.yaml` 多了 `phrases`（對話用的詞）。

## [Unreleased] — night-1226 N7：同時對戰、手機出聲（預設關）

- `features.versus`（RM2，需要 `rooms`、`phone_camera`）：2–4 人同時比，每人一支手機，其中一人可以用筆電鏡頭。全部通過架機檢查才一起倒數，只算開始之後的下數。限時賽斷線時間照走；耐久賽斷線 10 秒（`rooms.lost_s`）就結束那個人；重連後次數保留。
- `features.phone_voice`（PA1，需要 `phone_camera`、`rooms`）：提示由手機播放，筆電不重複。安全提示可以打斷其他語音，同時只播一句，沒有語音檔時用短嗶聲，手機上可以靜音。對外多開 `/voice/<lang>/<cue_id>.wav` 與 `/static/voice.js`。
- 手機畫面多了房間的比分；每支手機只收到自己的詳細資料。

## [Unreleased] — night-1226 N6：房間與輪流模式（預設關）

- `features.rooms`（RM1，需要 `players`）：`/rooms` 建立房間，輪流玩合作打 Boss、60 秒限時賽、耐久賽，可以讓分；大螢幕在 `/room/<房間碼>`。通過架機檢查後倒數 3、2、1 才開始計分。中斷的那一棒會重來，重開伺服器可以繼續。
- 手機掃 QR code 從 `/join/<房間碼>` 加入。對外只多開這一條；連續輸入錯誤 10 次暫停 1 分鐘。
- 比分規則在 `app/match.py`（純邏輯），參數在 `rooms.*`。新語音 5 句：`cue_go_3`、`cue_go_2`、`cue_go_1`、`cue_go`、`cue_turn_done`。

## [Unreleased] — night-1226 N5：多位玩家、沒人看就不畫預覽（預設關）

- `features.players`（HUB1）：右上角選玩家、新增、改名。每位玩家有自己的引擎、課表、標準值、XP、校準、語言與手機通行碼；錄檔只看得到自己的。筆電鏡頭同時只有一位能用，全部最多 4 人同時訓練（`rooms.max_players`）。
- `features.lazy_preview`：沒有人在看即時畫面時不畫也不壓縮影格。
- `web/access.py` 的 `ROUTES` 列出每一條路由是給誰的；加了新頁面沒有分類，測試會失敗。

## [Unreleased] — night-1226 N4：手機連線的 QR code（預設關）

- `features.phone_qr`（W2，需要 `phone_camera`）：首頁與動作卡頁顯示手機鏡頭頁的 QR code，在本機產生。通行碼只在 QR code 裡，不印在終端機。
- `tools/tunnel.ps1`：開 Cloudflare Quick Tunnel，把網址交給伺服器。說明在 `docs/setup/08_phone_camera.md`。

## [Unreleased] — night-1226 N3：檢討影片（預設關）

- `features.highlights`（RV1）：結算頁與訓練分析頁多了「檢討這一組」。逐下慢動作播放，畫出角度弧、需要到的位置（綠色虛線）、出問題的部位（紅色），並說明「看到什麼、差多少、下次怎麼做」；可和這組最好的一下並排比較，也能下載 `.webm`。
- 角度與門檻都是計數時的同一個訊號。整理錄檔在背景進行，有人在訓練時會停下來。
- `tools/review_clip.py` 的重播與繪圖移到 `src/coach/recording/review.py`；工具多了 `--lang en`，影片也畫出角度弧。

## [Unreleased] — night-1226 N2：經驗值與等級（預設關）

- `features.xp`（XP1，需要 `standards`）：每一組、打倒的 Boss、整份菜單做完都有 XP；每日同一動作家族做太多會遞減。參數與每張卡的分數在 `xp.*`。
- 存在 `players/<id>/xp.jsonl`，同一組只記一次。`uv run python -m coach.progress rebuild --dry-run` 可從錄檔重算。
- 畫面：右上角等級、結算頁與整場完成頁的明細。

## [Unreleased] — night-1226 N1：超標繼續做、個人標準值（預設關）

- `features.overtime`（BX1）：做到目標後可以繼續做；5 秒沒動作、連續 2 下無效、到上限、安全警示 3 次就結束。參數在 `overtime.*`。
- `features.standards`（PG1）：每張卡的標準值依表現調整，存在 `players/<id>/progress.json`；結算頁說明原因，可以改回。參數在 `progress.*`。
- 新語音 `cue_target_go_on`、`cue_overtime_done`（還沒合成時用嗶聲）。

## [Unreleased] - v4 BG1 + BG2: clearer jack timeout, walking away is not an attempt - 2026-12-26

### Changed
- Jumping jacks: a timeout now says that you did not return to the start position. The code `TIMEOUT` is unchanged.

### Fixed
- Free practice: when the last attempt is a tracking loss within `session.trailing_s` (3 s) before you end the set, it is
  not counted as an attempt or a reason any more (`summary.trailing` = its index). The table still lists it.
  `events.jsonl`, replay and the golden recordings are unchanged; workouts of a plan are counted as before.

## [Unreleased] - v4 ST1 + ST2: ready pose, corrected pictures - 2026-12-26

### Added
- Every card has a ready pose (one sentence in both languages, one picture `<id>_ready.png`): on the card page before the
  demonstration, on the live page and the phone until counting starts, and on the rest page for the next item.

### Fixed
- Jumping jack pictures: both sides have the same colour. In the step jack the stepping foot is on the floor and an arrow
  shows that it goes out to the side.
- Side plank, knee plank and long-lever plank have their own pictures; they all showed a standard plank before.
- Only the drawing changed. `sim/rig.py`, which also makes the synthetic test data, did not.

## [Unreleased] - v4 K1: result page review in both languages - 2026-12-26

### Changed
- The review on the result page (facts, tips, status texts, buttons) follows the page language; texts are in
  `i18n/*.yaml` under `coach.*`. In Chinese the local model gets a Chinese prompt and must answer in Traditional Chinese.
- Answers of the local model are checked harder: numbers must have been measured (both languages); in Chinese the next
  step must follow the chosen cue and causes that are not measured (fatigue, balance, muscles) are refused. A refused
  answer is retried once, then the rule-based tips are shown.
- The review says when the setup checks were skipped.

## [Unreleased] - v4 SK1: skip the setup checks, lock on again - 2026-12-26

### Added
- Live page: "Admin: skip checks" starts counting without the setup checks (`features.admin_skip`). It needs a skeleton;
  without one it waits. It applies to this set only, and only from this computer. Thresholds do not change, and
  detectors still switch themselves off when the view is wrong.
- Live page: "Lock on to me again" forgets the tracked person; works at any time, one person in view.
- Such a set is marked (`summary.setup_skipped`, event `setup_skipped`), shown on the result page, and not scored by
  `tools/validate_cards.py`.

## [Unreleased] - v4 BO1: boss gauntlet - 2026-12-26

### Changed
- A defeated boss is replaced at once by the next level (level 5 repeats) until the set ends. The combo carries over;
  only a rejected rep or a hold break resets it.
- The starting level can be chosen (1 to 5) on the card page; it defaults to the difficulty of the card.
- The result page shows bosses defeated, best combo and total damage. Older recordings still open.
- Boss HP is set in `config/defaults.yaml` (`battle.hp_base`, `battle.hp_per_level`).

## [Unreleased] - v4 PX1: automatic plans use verified cards only - 2026-12-26

### Fixed
- Leg raises, the side plank and burpees are no longer put into a weekly plan (`web.plan_exclude`). A family without a
  card left is replaced (leg raise -> plank, burpee -> jumping jack) or dropped when that family is already there.
- A saved plan that contains such a card shows a hint and a link to create a new one; it is not deleted.
- These cards are marked "In testing" and can still be practised freely.

## [Unreleased] - v4 fix pack from the 12/26 real-camera test - 2026-12-26

### Fixed
- The skeleton could disappear for a whole set when the person was locked while standing and lost for a moment while
  getting into position. Before anything is counted, the only person in view is now locked again after
  `perception.tier1.relock_after_s` (1.5 s). After the first rep or held second the subject lock is as strict as before.

### Added
- `tools/review_clip.py`: turns a recording into an annotated video, a contact sheet and a text diagnosis
  (hidden joints, jumping joints, why each rep did not count). It changes nothing.

## [Unreleased] - v4 L1: goal taxonomy - 2026-12-24

### Added
- `knowledge/goal_taxonomy.yaml`: body regions, clarifying questions, muscles and things to avoid, in both languages.
  Biceps, back and hamstrings are marked as not supported, with an honest message. No page uses it yet (L2).
- Tests keep it consistent with `muscles.yaml` and the catalog.

## [Unreleased] - v4 V1: check the new cards on real recordings - 2026-12-24

### Added
- `tools/validate_cards.py` replays recordings of the nine new cards, compares them with the hand-made ground truth
  and writes `docs/validation/new_cards.md`. `--sweep` suggests thresholds for cards that fail; it changes nothing.
- Recordings with zero frames are reported as "not recorded" instead of counting as a failure.
- `docs/validation/V-rec_錄製清單.md`: what to record and how.

## [Unreleased] - v4 A2: run a whole workout - 2026-12-24

### Added
- "Start" on the home page runs the whole plan: each set stops at its target of valid reps (or valid seconds), then a
  rest countdown leads into the next set. A server thread drives it; pages and the phone only display the state.
- `plans/run.json` records how every set ended (target, stopped, session ended, interrupted). After a restart the
  workout waits for "Continue" and repeats the unfinished set.
- On a rest day the home page lets you pick any day's workout.
- `session.target_reps`, `session.target_hold_s`, `session.finish_max_s`; without a target a set behaves as before.
- The phone page shows the target, reps left, rest countdown and next set (`plan` event on `/ws/cam`).
- Seven voice cues in both languages. Run `uv run python -m coach.build cues` to synthesise them.

### Fixed
- JSON files are written again after a short wait when another program has them open on Windows.

## [Unreleased] - v4 A1: weekly plan and today's workout - 2026-12-24

### Added
- "Use as my weekly plan" in the planner stores the plan in `COACH_DATA_DIR/plans/active.json`
  (`POST /api/plan/activate`, checked against the card catalog). It repeats weekly until replaced.
- The home page starts with today's exercises and estimated time, or the next training day on a rest day.
- Switch: `features.plan_runner`. Running the whole session automatically is A2.

## [Unreleased] - v4 C1: live explanation card - 2026-12-24

### Added
- A large card on the live page and the phone says why the last rep did not count: one main reason, for up to 4 s of
  source time or until the next rep starts. Related limbs turn red for 2 s. Valid reps show a small margin line.
- `ui.explain_card_s`, `ui.explain_joint_s`, `ui.explain_margin`; master switch `features.live_explain`.

### Changed
- `rom` in the web `rep` event is `null` when the rep was not measured to the end, so no angle is shown for lost tracking.

## [Unreleased] - v4 X1: why a rep did not count - 2026-12-24

### Added
- `engine/explain.py`: every `rep` event carries `explain` (reason code, joint, measured value, limit, difference).
- Reason codes for "person visible, posture condition not met": `KNEE_BENT`, `KNEE_ANGLE_OFF`, `LEG_NOT_DOWN`,
  `LEGS_UNEVEN`, `LEG_BELOW_HIP`, `TRUNK_NOT_FLAT`, `TRUNK_NOT_UPRIGHT`, `BODY_TOO_SMALL`; `OUT_OF_POSITION` is now
  also used for the push-up position gate.

### Changed
- `LOST_TRACKING` only means no skeleton or a required joint not visible. Counts and thresholds are unchanged.
- Live hints and tracking tips name only the joints the exercise needs.

## [Unreleased] - v4 W1: phone camera spike - 2026-12-24

### Added
- `/cam` + `/ws/cam`: a phone runs MediaPipe and sends skeletons only; the laptop counts, speaks and records
  (`features.phone_camera`, off by default). Counts and cues return on the same WebSocket.
- Vendored `@mediapipe/tasks-vision` 1.5.0 (hashes in `VENDOR.json`); its usage metrics are blocked by CSP.
- Dependency: `websockets`.

### Changed
- Requests with a non-local Host (tunnel, LAN IP) can only reach the phone page and its files; everything else is 403.
- CI also runs on pushes to `v4`.

### Verified
- iPhone (iOS 27.2.1, Safari) through the Cloudflare tunnel. Android is not tested.

## [Unreleased] - Training and Windows desktop extension - 2026-12-22

### Added
- Nine new exercise variations: three burpees, three leg raises and three jumping jacks (22 cards total).
- Exercise-specific prototype counting, generated muscle maps/mannequin demonstrations and bilingual text.
- Subject locking for background passersby, short tracking gaps and detection-order changes.
- One-click browser launcher, desktop window, portable Windows build and optional Inno Setup installer.
- Manual Windows portable-build workflow and push preparation report.

### Fixed
- Setup stillness gate uses reliable, visible landmark displacement over a short window instead of filter residuals.
- Packaged models are included even when a developer has a separate model directory configured.

### Validation
- Prior source startup smoke test and 32 setup/asset regression checks passed.
- Windows EXE, installer, physical webcam and audio remain to be tested.
- See PACKING_REPORT.md for current validation status and remaining checks.

## [Unreleased] — v1 branch, code pack B (Day 1 afternoon) — 2026-11-22

### Added
- Browser UI `python -m coach.web` (FastAPI + Jinja + ~75 lines of JS): home with self-check, exercise rows
  (difficulty / muscle), variation card page ("Which muscles?" with evidence level and sources, how-to, cautions,
  camera placement diagram, slow-down switch), live page (server-side MJPEG preview + SSE counters, cues, setup
  checklist, start-position knobs), summary page (valid/attempted, invalid reasons, per-knob variation match,
  safety alerts, muscle map). Bilingual; language switch changes screen and voice.
- `EngineService`: the same capture → inference → engine → audio loop as `live.run()` in a background thread;
  camera reconnect every `web.camera_retry_s`; exceptions become an `error` event and the set is saved;
  standing-calibration mode; replay mode (a recorded set through the same pipeline).
- `/health` self-check (catalog, knowledge, card images incl. staleness, voice cache, pose model, camera probe,
  calibration, font, data folder) with fix instructions on the home page.
- Knowledge packs `coach.kb`: schema (07 §3), validator (07 §7 hard failures / warnings), field-level merge
  (07 §10, conflicts mark a card `pending`), CLI `validate` / `diff` / `schema --json`; `vanilla_v0.yaml` in repo;
  `knowledge/muscles.yaml` vocabulary.
- Build tools `python -m coach.build {all|musclemap|mannequin|cues}`: self-drawn body map polygons
  (`assets/bodymap/`), per-card front/back muscle maps (dashed outline = practice-level evidence), rig-driven
  2-second mannequin GIFs with props (chair, wall, box), voice synthesis wrapper (edge → SAPI fallback).
- Profile `judge` (skeleton-only preview, 60 s idle → home, no debug controls); `tools/setup/start_coach.cmd`,
  `start_judge.cmd`; `tools/lang_share.py` (Python share of the GitHub language bar).
- Dependencies: fastapi, uvicorn, jinja2, python-multipart; dev: httpx.

### Changed
- Prescription overlay panel moved to the left so it no longer covers the setup checklist.

## [Unreleased] — v1 branch, code pack A (Day 1 morning) — 2026-11-21

### Added
- Variation catalog: `catalog/{pushup,squat,plank}.yaml` (13 MVP cards) and `coach.catalog` (`VariationSpec`,
  loader with cross-checks: cue ids in both languages, registered metrics, view contract, detectors, FSM overrides).
- Prescription loop `engine/prescription.py` (03 §3, D8): intro cue → static knobs at the start position
  (`contact`/`incline`/`width`, 1 s hold, correction cue every 3 s, 10 s timeout) → per-rep `rom`/`tempo`/width drift
  checks → `variation_mismatch` after 2 consecutive misses. Counting is never changed by the loop.
- Two-stage squat flow (E2): stance measured frontally, then a second setup check and view freeze side-on.
- Detectors `PU_SAG` (body line, 10°, 100 ms, DESCEND/BOTTOM/ASCEND) and `SQ_VALGUS` (drop of the 2D knee/ankle
  ratio vs. the same set's standing baseline, 25 %, 120 ms, DESCEND/BOTTOM). Detector `phases`/`signal` config keys;
  per-card detector overrides (knee push-up uses `body_line_knee_deg`).
- Features: `hand_width_ratio_3d`, `stance_width_ratio_3d`, `stance_width_ratio_sh`, `kasr_3d`, `knee_angle_3d`,
  `elbow_angle_3d`, `split_length_ratio`, `front_knee_angle`, `knee_floor_gap`, `body_line_knee_deg`.
- Synthetic rig: body height, supports (chair/box/knees/wall), hand and stance width, valgus injection, split stance,
  yaw schedules; push-up sag events.
- Tools: `tools/view_sweep.py` (view-angle error sweep with a persistent-bias noise model) and `tools/k1_sweep.py`
  (support-line geometry vs. height and chair height); reports in `docs/mvp/`.
- CLI: `--variation`, `--slow`, `--list-variations`; session view `oblique_lateral` (45–65°).
- Cues `cue_pu_wall`, `cue_sq_chair`, `cue_turn_lateral` (cognitive, both languages) → 97 cues.

### Changed
- View contract: `knee_angle` reliable 60–90° (was 55–90°), `elbow_angle` 55–90° (was 45–90°),
  `hand_width_ratio` 0–55° (was 0–30°), based on `docs/mvp/view_sweep.md`.
- CI also runs on pushes to `v1` and smoke-tests two variation cards.

## [0.3.0] — 2026-10-25 — Week 3

### Fixed
- `test_mediapipe_backend_fails_loudly_without_model` failed on machines with `COACH_MODELS_DIR` set (the environment
  variable rightly overrides the argument). The test now removes it; every test runs with an isolated
  `COACH_DATA_DIR`, so test runs no longer leave sessions in the user's data folder.
- View estimation for lying bodies: the shoulder/hip-width method is meaningless when prone, so the 3D method is
  trusted when torso lean exceeds 55°.
- With `num_poses: 1` the "single person" setup check is reported as `unknown` (cannot be observed), not `pass`.

### Added
- Push-up counting with a posture gate (`engine.fsm.<ex>.posture_feature/posture_band`) so standing up or lying down
  is never counted as a rep (T3.1). New feature `support_incline_deg` (foot→hand support line).
- `engine.hold.HoldFSM`: plank total / effective time under tension with asymmetric hysteresis, break reasons
  `SAG`/`PIKE`/`LOST_TRACKING`/`OUT_OF_POSITION` (T3.2).
- Bilingual UI strings (`i18n/`) and cue library (`knowledge/cues/`, 94 cues, 44 reflex) with run-time language
  switching (`l`); CJK text rendering via Pillow with an English fallback (T3.3).
- `tools/synth_cues.py` (engines `sapi`, `edge`, `kokoro`, `tone`) and a manifest-verified WAV cache (T3.4);
  `notebooks/02_synth_cues_colab.ipynb` for Kokoro.
- `coach.audio`: PortAudio callback engine (WASAPI preferred, device sample rate), beep prefix, cooldown, L0
  pre-emption, per-cue timestamps; `null` backend for headless runs; `tools/audio_check.py` (T3.5).
- Latency tools: `--flash` screen marker, `tools/latency_report.py` (internal breakdown), `tools/latency_hs.py`
  (high-speed-video trials), `tools/bench_infer.py` (`num_poses` / model cost) (T3.6).
- First L0 detector `PL_SAG` on the low-latency feature branch, with phase, view-contract, time-window confirmation,
  cooldown and keypoint-confidence gates (T3.7).
- Golden-session regression: `tools/golden.py`, `tests/data/golden/` (three synthetic placeholders, skeleton only).
- Recording format: new event kinds `hold_break`, `detection`, `cue`; `meta.lang`, `meta.audio` (still schema 1).
- Docs: `docs/runbook_w3.md`, `docs/setup/07_audio_tts.md`, `docs/NEEDS_FROM_YOU_v3.md`.

### Changed
- `perception.tier1.num_poses` default 2 → 1 (empty background); `laptop_demo` pins the camera to index 0 / MSMF.
- Synthetic rig supports prone poses (`pushup`, `plank`, with scripted sag events).
  `source.synthetic.motion: auto` (new default) follows `--exercise`.
- New dependency `pillow`; build-time dependency group `tts` (`uv sync --group tts`).

## [0.2.0] — 2026-10-11 — Week 1 fixes + Week 2

### Fixed (found on the author's Windows 11 laptop)
- **Smart App Control** blocked the uv-managed Python's `_ssl` module (`unknown url type: https`) and the unsigned
  `.venv\Scripts\*.exe` launchers (`os error 4551`). `bootstrap.ps1` v2 now installs python.org Python 3.11 and sets
  `UV_PYTHON_PREFERENCE=only-system` when SAC is on; every command in docs/CI uses `uv run python -m …`;
  `tools/fetch_models.py` falls back to the signed `curl.exe`.
- **Built-in MIPI camera not visible to DirectShow.** Camera opening now tries Media Foundation then DirectShow
  (`source.camera.api: auto`), scans indices (`index: auto`), rejects black frames, retries without MJPG, and reports
  every attempt in `CameraOpenError`. `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` is set before importing OpenCV.

### Added
- `tools/setup/diagnose_windows.ps1` (read-only environment diagnosis), `tools/camera_probe.py`.
- Feature layer `coach.features` — 12 named, None-aware features (T2.1).
- `coach.engine.fsm.RepFSM` — pure, event-based rep counter with hysteresis, dwell, ROM gate, per-rep violations,
  physiological tempo, gap and timeout handling (T2.2) and 20 unit tests (T2.3).
- `tools/fit_fsm.py` — threshold fitting from labelled recordings (`--condition normal|half|pattern:…`) (T2.4).
- `coach.recording` — non-blocking `SessionRecorder` with `video_idx` alignment and atomic `meta.json` (T2.5);
  format documented in `docs/en/recording_format.md`. `tools/session_meta.py` to list/inspect/annotate sessions.
- `coach.engine.setup_check.SetupValidator` — six setup checks with hold time; view frozen when setup passes (T2.6).
- `knowledge/view_contract.yaml` + `coach.engine.view_contract.ViewContract.can_diagnose()`.
- Debug UI: guide silhouette, checklist, counter, phase, signal sparkline (T2.7).
- Minimal replay source/backend (`--profile replay`), pulled forward from W5 (T2.8, added task).
- MediaPipe `num_poses: 2` with subject tracking; `PoseFrame.n_persons`.
- CLI: `--exercise`, `--view`, `--subject`, `--condition`, `--no-record`, `--no-setup-check`.
- `notebooks/01_colab_env_check.ipynb` — Colab as the second machine (lockfile install, tests, env report, cross-machine replay).
- English documentation: `README.md`, `docs/en/{setup_quickstart,conventions,recording_format}.md`; Traditional
  Chinese README moved to `README.zh-TW.md`.

### Changed
- Synthetic source: per-rep depth pattern, standing lead-in, configurable person count; brighter background.
- `models/models.lock.json` is always read from the repository, regardless of `COACH_MODELS_DIR`.
- Ruff ignores E501 (CJK text width).

## [0.1.0] — Weeks 0–1

Foundation: uv environment and Windows bootstrap, camera/video/synthetic sources, MediaPipe Tasks backend,
registry and layered strict config, profiler, One Euro (stable + L0 branches), ISB body frame, gravity and roll
calibration, view azimuth estimation, synthetic ground-truth rig, contract tests, CI on Windows and Linux.
