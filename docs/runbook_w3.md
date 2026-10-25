# Runbook：第 3 週（含 W0–W2 回補清單）

> 對應 `執行計畫_1.md` 第 3 週（T3.0–T3.7）。程式版本 **0.3.0**。
> 您目前的位置：環境修好了（SAC 對策生效、內建鏡頭可用），**W2 從「T2.4 錄測試影片」之後都還沒做**。
> 所以本週分兩段：**§2 先回頭把 W0–W2 的實機部分補完**（約 4.5 h，一個人做得完的先做），**§3 再做 W3 本身**。
> 需要您回覆的事整理在 [`NEEDS_FROM_YOU_v3.md`](NEEDS_FROM_YOU_v3.md)；那三項需要同學的工作都不擋本週進度。

---

## 0. 時間帳

| 區塊 | 估時 | 一個人可以做？ |
|---|---|---|
| §1 套用 0.3.0 | 0.5 h | ✅ |
| §2 W0–W2 回補（T3.0） | 4.5 h | 大部分 ✅；兩項要同學（可延後） |
| T3.1 伏地挺身擬合 | 1.0 h | ✅（自己）；同學的資料併入 #8 |
| T3.2 棒式 HoldFSM | 1.0 h | ✅（程式已寫好：讀懂 + 實機） |
| T3.3 i18n + Cue 庫 | 1.0 h | ✅（同上） |
| T3.4 預合成語音 | 1.5 h | ✅ |
| T3.5 音訊 | 1.0 h | ✅ |
| T3.6 高速攝影延遲 | 2.5 h | ✅（需要一支能拍 240 fps 的手機） |
| T3.7 棒式塌腰 L0 | 1.0 h | ✅ |
| devlog + push | 1.0 h | ✅ |
| **合計** | **15.0 h** | 程式已寫好，比原計畫 19 h 少；多出的時間留給 §2 |

---

## 1. 套用 0.3.0（約 30 分鐘）

```powershell
cd D:\Projects\coach
git status                                        # 先看有沒有自己改過、還沒 commit 的檔
# 解壓 coach_w3.zip 覆蓋到 D:\Projects\（同名覆蓋；不要刪 .venv、.git、您自己的 find_symbol.py 等）
Get-ChildItem -Recurse .\tools\setup\*.ps1 | Unblock-File
uv sync --locked                                  # 新增 Pillow（畫中文字）
uv run python -m pytest -q                        # 全部 passed（camera/model 標記者可能 skipped）
```

**上週那個失敗的測試**（`test_mediapipe_backend_fails_loudly_without_model`）已修正。原因不是程式錯：
您的使用者環境變數 `COACH_MODELS_DIR` 指向真的模型，而它的優先權高於測試傳入的空資料夾，所以「缺模型時要報錯」
沒有發生；CI 沒有這個變數所以通過。現在測試會先移除該變數。另外所有測試都改寫到暫存資料夾，
**不會再在您的 `D:\proj\data` 留下測試錄檔**。

| 新的東西 | 位置 |
|---|---|
| 棒式計時、伏地挺身姿勢閘門、第一個 L0 偵測器 | `engine/hold.py`、`engine/detectors/`、`app/session.py` |
| 雙語：畫面字串、語音提示庫 | `i18n/*.yaml`、`knowledge/cues/*.yaml`、`src/coach/i18n.py`、`app/text.py` |
| 音訊：預合成、播放、延遲時間戳 | `tools/synth_cues.py`、`src/coach/audio/`、`tools/audio_check.py` |
| 量測工具 | `tools/latency_report.py`、`tools/latency_hs.py`、`tools/bench_infer.py`、`tools/golden.py` |
| 設定變更 | `laptop_demo.yaml`：鏡頭寫死 index 0 / MSMF；`num_poses` 預設改 1 |
| 文件 | 本檔、`docs/setup/07_audio_tts.md`、`docs/NEEDS_FROM_YOU_v3.md` |

---

## 2. 回補 W0–W2（T3.0，約 4.5 h）

照這個順序做：前面的結果是後面的輸入（例如 W0 的音訊量測決定 T3.5 的 blocksize）。
每一項做完就寫一行 devlog，**不需要等全部做完才 commit**。

### 2.1 一個人就能做（約 3.5 h）

| # | 原任務 | 做什麼 | 指令 | 產出 | 時間 |
|---|---|---|---|---|---|
| A | W0 T0.1 | 最小迴圈 + 相機 API 對照 | `uv run python tools/smoke_test.py`（Esc 結束）<br>`uv run python tools/smoke_test.py --api dshow` | `docs/devlog/w0_smoke/*.json` | 15 min |
| B | W0 T0.1 | **音訊延遲**（T3.5 的 blocksize 依此決定） | `uv run python tools/audio_latency.py`（喇叭對著麥克風；或用 AT2020USB-X 的耳機貼近麥克風） | `docs/devlog/w0_smoke/audio_latency_*.json` | 15 min |
| C | W0 T0.4 | 錄 30 秒側面深蹲、畫膝角曲線 | `uv run python tools/record_clip.py --seconds 30`<br>`uv run python tools/knee_curve.py <影片>` | `docs/devlog/w0_knee/*.png` | 20 min |
| D | W2 T2.6 | **架機檢核六項截圖** | `uv run python -m coach --exercise squat --view lateral --no-record`，照 `runbook_w2.md` §T2.6 表格逐項製造失敗、按 `s` 截圖 | 6 張截圖 → devlog | 30 min |
| E | W2 驗收 | **深蹲 10 下含 3 下半程** | `uv run python -m coach --exercise squat --view lateral --subject s01 --condition pattern:FFHFFHFFHF` | 終端機 7 VALID + 3 HALF_REP；結束時回答 RIR | 15 min |
| F | W2 T2.4 | **自己的擬合資料**（至少 2 段） | E 那段 + 再錄一段 `--condition pattern:FFHFFHFFHF`（或 normal + half 各一段） | 錄檔 | 15 min |
| G | W2 T2.4 | 擬合（先用自己一個人的資料） | `uv run python tools/fit_fsm.py "$env:COACH_DATA_DIR\sessions\*_squat_*"` | `docs/devlog/w2_fit/fit_squat.*` | 20 min |
| H | W2 T2.5 | 檢查錄檔 | `uv run python tools/session_meta.py list` → 全部 `complete`、RIR 有填 | — | 5 min |
| I | W2 T2.6 | **`num_poses` 1 vs 2 的代價**（取代上週「按 p 抄數字」） | `uv run python tools/bench_infer.py --session "$env:COACH_DATA_DIR\sessions\<E 那段>"` | `docs/devlog/w3_bench/infer_*.md` | 10 min |
| J | W2 T2.8 | **黃金錄檔**：E 或 F 中您確定正確次數的那段 | `uv run python tools/golden.py add "<目錄>" --name s01_squat_lateral_7of10 --expect-valid 7 --expect-attempted 10 --note "自己數過"` | `tests/data/golden/s01_…/` | 10 min |
| K | W0 T0.5 / T0.7 | Colab：`00_smoke`（上傳速度）與 `01_colab_env_check`（第二台機器） | 見 `docs/setup/05_colab.md` | `docs/devlog/w0_colab_result.json`、`env/` | 40 min |
| L | W0 | 推上 GitHub、加助教 | `docs/setup/03_git_github.md` §3 | — | 15 min |

**關於 I（num_poses）**：您說「背景無人、只有主體一人」，所以 0.3.0 已把預設改成 `num_poses: 1`。
這時架機清單的「單人」會顯示 **`[??] 單人模式未檢查`**——這是誠實的顯示（模型只找一個人，就看不到第二個人），
不擋放行。I 的數字是為了 Demo 現場：如果現場背景會有人走動，到時用這份數字決定要不要改回 2。

**關於 J（黃金錄檔）**：預期次數必須是**您自己數的真實次數**，不是系統當時印的數字——否則回歸測試只會保護錯誤。
repo 裡目前有三段**合成**的佔位黃金錄檔（`syn_*`），您加入真人的之後它們可以保留。只放您自己的錄檔。

### 2.2 需要同學（約 1 h，可以延到 W4，不擋本週）

| # | 原任務 | 做什麼 | 對應 NEEDS v3 |
|---|---|---|---|
| M | W1 T1.6 | 0/45/90°（或 7 點）視角實測：`uv run python tools/view_check.py` | #9 |
| N | W1 驗收 | 舉左手 → 畫面上藍色、標 L（鏡像開、關各一次） | #9 |
| O | W2 T2.4 | 2 位同學各錄 ≥ 2 段深蹲（`--subject s02`、`s03`），重跑 G | #8 |

同學的錄檔：**只存在您的筆電**，不上雲、不放進 repo、不當黃金錄檔（同意書在 W5 才涵蓋）。

### 2.3 W2 驗收（補完 §2.1 後）

| 項目 | 狀態來源 |
|---|---|
| 深蹲 10 下含 3 下半程計數正確 | §2.1 E |
| 四個 FSM 單元測試 | `uv run python -m pytest tests/test_fsm.py` |
| 架機檢核拒絕太近／太暗／鏡頭歪 | §2.1 D |
| 每次跑都自動錄檔，meta.json 完整 | §2.1 H |
| 側面 `can_diagnose("squat","SQ_VALGUS",…) == "off"` | `tests/test_view_contract.py`；實機：放行時印出 `view frozen at ~90 deg` |

```powershell
git add -A ; git commit -m "W2 on-device acceptance: screenshots, fit, golden session" ; git tag -a w2-done -m "W2 done" ; git push --tags
```

---

## 3. 第 3 週任務

### T3.1 伏地挺身（1.0 h）

FSM 是通用的；`engine.fsm.pushup`（`elbow_angle`：160 / 150 / 90 / 100）已在 config。W3 新增**姿勢閘門**：
`incline_deg` 不在 −40°…+45° 時主訊號視為「沒有」——站著時手臂也是直的，沒有閘門的話，趴下或起身都可能被算成一下
（`tests/test_session_e2e.py::test_pushup_posture_gate_ignores_standing_person`）。

**架設**：鏡頭高度 0.5–0.7 m、距離 2.0–2.5 m、正側面。人趴下後、骨架穩定 1 秒，架機檢核才放行。

```powershell
uv run python -m coach --exercise pushup --view lateral --subject s01 --condition pattern:FFHFFHFFHF
uv run python tools/fit_fsm.py "$env:COACH_DATA_DIR\sessions\*_pushup_*" --exercise pushup
```

| 看什麼 | 期望 |
|---|---|
| 頂端肘角 | ≥ 160°（手臂打直）；若您頂端只到 155°，`top_enter` 要依擬合結果下調 |
| 底部肘角 | 標準 ≤ 90°、半程 > 100° |
| `[??] 相機水平 需先站立校準` | 預期：趴著量不到翻滾角。先站在鏡頭前按 `c` 校準 3 秒，再趴下 |

### T3.2 棒式 HoldFSM（1.0 h：讀懂 + 實機）

讀 `src/coach/engine/hold.py` 開頭的註解（計時規則）與 `tests/test_hold.py`（12 個測試）。

| 參數（`engine.hold.plank`） | 值 | 意義 |
|---|---|---|
| `signal` | `body_line_deg` | + = 塌腰、− = 翹臀（三點內角無法超過 180°，所以不用 hip_angle） |
| `band` | [−10, 8] | 合格帶 |
| `enter_s` / `break_confirm_s` / `resume_confirm_s` | 0.6 / 0.4 / 0.6 | 不對稱遲滯，偏嚴格 |
| `posture_band`（`incline_deg`） | [−35, 40] | 站起來或跪下 → 暫停計時 |

```powershell
uv run python -m coach --exercise plank --view lateral --subject s01
```

做 60 秒：前 20 秒標準、中間刻意塌腰 5 秒、再標準 15 秒、刻意翹臀 3 秒、標準到結束。
畫面右下角顯示 `總計 / 有效`，終端機印出 `[hold] break #1 SAG`、`#2 PIKE`。結束時的 JSON 有 `hold.total_s`、`effective_s`。

### T3.3 i18n + Cue 庫（1.0 h：讀懂 + 實機）

| 檔案 | 內容 |
|---|---|
| `knowledge/cues/zh_TW.yaml`、`en.yaml` | 94 句（反射軌 44 句），來源 `A_knowledge_draft_en.md` §10–§11 |
| `i18n/zh_TW.yaml`、`en.yaml` | 畫面字串（架機清單、計數面板、相位、原因代碼） |
| `src/coach/i18n.py` | `t(key)`、`cue_text(cue_id)`、執行中切換 |
| `src/coach/app/text.py` | 在 OpenCV 視窗畫中文（微軟正黑體 `C:\Windows\Fonts\msjh.ttc`；找不到就自動改英文） |

視窗中按 **`l`** 切換語言：畫面與語音一起換。`--lang en` 直接以英文開始。
`tests/test_cues.py` 檢查：兩語言 key 一致、`{placeholder}` 一致、反射軌中文 ≤ 12 字／英文 ≤ 8 words、每個 reason 代碼都有翻譯。

### T3.4 預合成語音（1.5 h）

完整說明：[`setup/07_audio_tts.md`](setup/07_audio_tts.md)。最短路徑：

```powershell
uv sync --group tts
uv run python tools/synth_cues.py --engine sapi --list-voices     # 要看到 lang=404 的語音
uv run python tools/synth_cues.py --lang all --engine sapi        # 沒有繁中語音 → --engine edge
uv run python tools/synth_cues.py --verify                        # zh_TW 44 ok、en 44 ok
```

先聽聽看（T3.5 的 `audio_check.py`）。音質不滿意就換 `edge`（需網路，只在建置期）或 Colab 的 Kokoro。
**選定的引擎與理由寫進 devlog**——報告要說「為什麼是這個聲音」。

### T3.5 音訊（1.0 h）

```powershell
uv run python tools/audio_check.py --list
uv run python tools/audio_check.py                     # 用 §2.1 B 的結果決定 blocksize
uv run python tools/audio_check.py --blocksize 128
```

讀 `src/coach/audio/engine.py` 開頭的設計說明：WASAPI、callback、警示音先響（80 ms）、4 秒冷卻、
L0 搶佔 L1–L3、反射軌搶佔認知軌、每次播放的時間戳。`tests/test_audio.py` 用假的音訊串流驗證這些行為。
選定值寫進 `config/profiles/laptop_demo.yaml` 的 `audio:`。

### T3.6 高速攝影延遲量測（2.5 h，本週最重要的產出）

**架設**：鏡頭側面拍棒式；手機 240 fps 放在能同時拍到「您的身體」與「筆電螢幕」的位置；喇叭（不要藍牙）開大聲。

```powershell
# 1) 跑一組棒式，--flash：每次 L0 提示的那一幀，螢幕邊框閃白（手機拍得到）
uv run python -m coach --exercise plank --view lateral --subject s01 --condition latency_test --flash
#    手機開始錄 240 fps → 做 10 次「標準 → 刻意塌腰 → 回正」，每次間隔 > 5 秒（冷卻 4 秒）
# 2) 內部延遲拆解（同一段錄檔）
uv run python tools/latency_report.py --latest
# 3) 數影片幀號：VLC 開原始檔（不要用手機相簿的慢動作播放），按 e 逐格；填表
uv run python tools/latency_hs.py --template docs\devlog\w3_latency\hs_trials.csv
uv run python tools/latency_hs.py docs\devlog\w3_latency\hs_trials.csv
```

| 幀號 | 怎麼判斷 |
|---|---|
| `f_onset` | 髖部開始往下掉、身體線第一次看得出彎的那一幀 |
| `f_flash` | 螢幕邊框變白的第一幀 |
| `f_audio` | 波形上警示音開始的那一幀（剪輯軟體看波形；手機影片沒聲音就留空，見 `latency_hs.py` 說明） |

**報告要的兩張表**：`hs_result.md`（總延遲 P50/P95，目標 P95 ≤ 200 ms）與 `internal_<錄檔>.md`（各段拆解）。
總延遲 − 內部合計 ≈ 相機曝光到擷取那一段。

**若 P95 > 200 ms**，依序檢查（每改一項重量 10 次）：

1. 確認窗 `engine.detectors.PL_SAG.confirm_ms`（80 → 50）
2. `audio.blocksize`（256 → 128）、`audio.hostapi` 確認是 WASAPI
3. L0 支線 One Euro：`filtering.l0_branch.mincutoff`（3 → 5）
4. `perception.tier1.model`（full → lite）
5. 相機：`source.camera.fps`（30 → 60，若鏡頭支援）

### T3.7 棒式塌腰 L0（1.0 h：讀懂 + 實機）

`src/coach/engine/detectors/`：`base.py`（五道閘的最小版本）、`pl_sag.py`（第一個偵測器）。
W4 的 T4.1 會把它抽成 `Guarded` 裝飾器——先有一個具體例子，抽象才不會抽錯。

| 閘 | W3 的做法 |
|---|---|
| 相位 | 棒式在 HOLD / BROKEN 才判定 |
| 視角 | 查**凍結**視角的 `can_diagnose("PL_SAG")`：off → 不說；degraded → 閾值 × 1.25 |
| 時間確認 | 超標持續 80 ms（時間窗，不是幀數） |
| 冷卻 | 4 s |
| 關鍵點信心 | `kp_conf < 0.4` → 不說 |

訊號取自 **L0 支線**（輕濾波、延遲低）的 `body_line_deg`；HoldFSM 用穩定支線。兩者看同一個量、目的不同：
偵測器 80 ms 就提醒（即時），HoldFSM 0.4 s 才記為中斷（計時、嚴格）。

**已知現象**：未做站立校準時，側面棒式的視角信心約 0.4，合約判為 `degraded`，閾值放寬為 10°（畫面顯示「信心：中」）。
站立校準（`c`）後信心會提高。W4 調整偵測器時會用真實錄檔重新檢視這個門檻（NEEDS v3 §3）。

---

## 4. 第 3 週驗收

| 項目 | 自動化 | 真人（您做） |
|---|---|---|
| W2 真人驗收完成；`num_poses` 與 Demo 攝影機已決定 | — | §2.3；`num_poses` = 1（I 有數字）；鏡頭 = 內建 index 0 MSMF |
| 三個動作都能正確計數 | `test_session_e2e.py`（深蹲、伏地挺身 7/10、棒式計時） | T3.1、T3.2 |
| 棒式顯示「總 60 s／有效 47 s」，HoldFSM 有單元測試 | `test_hold.py::test_sixty_second_plank_display_numbers` | T3.2 截圖 |
| 雙語音訊快取各約 45 個檔案，manifest 驗證通過 | `test_audio.py`（tone 引擎） | `synth_cues.py --verify`：44 + 44 ok |
| **延遲 P95 有實測數字**（含拆解表） | `test_latency_tools.py` | T3.6 的兩張表 → devlog |
| 語言可在執行時切換，音訊跟著換 | `test_audio.py::test_language_switch_loads_other_bank`、`test_overlay.py` | 按 `l` |
| 黃金錄檔回歸 | `test_golden.py`（3 段合成 + 您加入的） | §2.1 J |

```powershell
uv run python -m pytest -q
git add -A ; git commit -m "W3: push-up, plank hold, bilingual cues, reflex audio, latency" ; git tag -a w3-done -m "W3 done" ; git push --tags
```

---

## 5. 給 W4 的備忘

- 偵測器骨架（`TimedDetector`）已有五道閘；W4 把它變成 `@guarded` 裝飾器並補上 SQ_VALGUS、PU_FLARE 等 7 個
- `FrameState.features_l0` 目前只算 `body_line_deg`；W4 依偵測器需要加入 `kasr`、`elbow_flare_deg`
- 知識庫 W6 的伏地挺身傾角處方請用 **`support_incline_deg`**（腳→手支撐線），不是 `incline_deg`（W3 發現：標準伏地挺身頂端 `incline_deg` 約 20°）
- 側面躺姿的視角信心偏低（見 T3.7 已知現象），W4 用真實錄檔決定要不要調整 `kp_conf` 的計算方式
