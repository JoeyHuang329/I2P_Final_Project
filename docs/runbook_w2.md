# Runbook：第 1 週修正 + 第 2 週（照著做就會過驗收）

> 對應 `02_plan_part1.md` 第 2 週（T2.1–T2.7）＋您在筆電上實測到的 W1 問題。
> 英文版重點：[`docs/en/setup_quickstart.md`](en/setup_quickstart.md)、[`docs/en/recording_format.md`](en/recording_format.md)。
> 新增兩項任務 **T2.8**、**T2.9**（§4）。與計畫書的差異與理由：[`NEEDS_FROM_YOU_v2.md`](NEEDS_FROM_YOU_v2.md) §3。

---

## 0. 時間帳

| 區塊 | 原計畫 | 本版 | 說明 |
|---|---|---|---|
| W1 修正（SAC、相機） | — | **+2.0 h** | 套用新版、跑診斷、排查相機、（可能）買 USB webcam |
| T2.1–T2.7 | 19.0 h | **15.0 h** | 程式已寫好；您的工作是讀懂、實機驗收、錄資料、擬合、寫 devlog |
| T2.8 Replay-first 回歸（新增） | — | +1.0 h | |
| T2.9 錄製協定與資料衛生（新增） | — | +1.0 h | |
| **合計** | 19.0 h | **19.0 h** | |

省下的時間仍請投在「讀懂」：`engine/fsm.py`（約 220 行）與 `recording/recorder.py` 是後面八週最常被呼叫的兩個模組。

---

## 1. 先套用 W1 修正（約 2 h）

### 1.1 更新程式（保留 `.venv` 以外的您自己的東西）

```powershell
cd D:\Projects\coach
# 1) 備份您改過的檔案（若有）：git status 看一下
git status
# 2) 解壓新版 zip 覆蓋到 D:\Projects\coach（覆蓋同名檔案即可；不用刪 data\、.git\）
# 3) 解除 zip 標記，否則 .ps1 可能被擋
Get-ChildItem -Recurse .\tools\setup\*.ps1 | Unblock-File
```

### 1.2 診斷 → 重建環境

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\setup\diagnose_windows.ps1        # 只讀；輸出存到 docs\devlog\env\
Remove-Item -Recurse -Force .venv                                                    # 舊 .venv 是 uv 下載的 Python 建的
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1 -PythonSource system
# ★ 開一個新的終端機（新環境變數才生效），然後：
uv run python -c "import ssl, sys; print(sys.executable); print(ssl.OPENSSL_VERSION)"
uv run python tools/fetch_models.py                 # urllib 或 curl.exe 其中一個會成功
uv run python -m pytest -q                          # 全部 passed（camera 標記者 skipped）
```

| 期望 | 若不是 |
|---|---|
| `sys.executable` 在 `...\.venv\Scripts\python.exe`，且 `.venv\pyvenv.cfg` 的 `home` 指向 `...\Programs\Python\Python311` | `.venv` 沒重建：刪掉再 `uv sync --locked` |
| `OpenSSL 3.x` | 仍是 uv 的 Python：確認新終端機中 `$env:UV_PYTHON_PREFERENCE` = `only-system` |
| pytest 不再出現 os error 4551 | 您打成了 `uv run pytest`；改 `uv run python -m pytest` |

### 1.3 相機

```powershell
start microsoft.windows.camera:                     # Windows 相機 App 看得到畫面嗎？
uv run python tools/camera_probe.py                 # 逐一試 index × MSMF/DSHOW，存縮圖拼貼
uv run python tools/smoke_test.py                   # 自動選；Esc 結束，JSON 進 docs\devlog\w0_smoke\
```

決策樹：

```
Windows 相機 App 有畫面？
├─ 否 → 驅動/權限/硬體。看 06_windows_troubleshooting.md §2.2–2.3；
│        30 分鐘內解不了 → 放棄內建鏡頭，改 USB webcam（§2.6），不要卡在這裡
└─ 是 → camera_probe 有任何 ok？
        ├─ 是 → 完成。記下 "auto would pick" 那一行到 devlog
        └─ 否（全部 not_opened）→ 關掉 Camera App 再試（同時只能一個程式用）；
                                   仍失敗 → 把 probe JSON + diagnose txt 傳給我
```

**無論內建鏡頭能不能用，W2 錄資料都建議用三腳架上的 USB webcam**（理由見 06 §2.6）：
`uv run python -m coach --exercise squat --set source.camera.prefer_external=true`

---

## 2. 第 2 週任務

### T2.1 特徵層（2.5 h → 讀懂 1 h + 驗證 0.5 h）

| 檔案 | 看什麼 |
|---|---|
| `src/coach/features/core.py` | `Feature(value, conf)`、`@feature` 登記、`compute_all`；**每個特徵都可能回 None** |
| `src/coach/geometry/angles.py` | `fused_angle`：左右以可見度加權，兩側都不可信 → `(None, 0)` |
| `tests/test_features.py` | 名稱釘死（W6 知識庫會引用）、符號約定、None 語意 |

目前 12 個特徵：`knee_angle`、`elbow_angle`、`hip_angle`、`body_line_deg`、`torso_lean_deg`、`incline_deg`、
`hip_knee_dy`、`kasr`、`stance_width_ratio`、`hand_width_ratio`、`heel_lift`、`torso_len_px`。

**練習（devlog）**：把 `knee_angle` 的 `_fused` 改成「直接取左側」，跑 `uv run python -m pytest tests/test_features.py`，
看哪個測試紅、為什麼（提示：yaw=90 時左側是遠側）。改回來。

### T2.2 FSM（3.5 h → 讀懂 1.5 h）

`src/coach/engine/fsm.py` 開頭的註解列出相對計畫書範例的 5 個修正；最重要的兩個：

1. **SETUP → TOP 需要「站直並停留」**：一開機就蹲著的人，站起來那一下不算。
2. **時間是生理定義**：離心 = 最後一次在頂端 → 最低點；計畫書的「閾值到閾值」在正常 2.5 秒的一下只量到約 0.49 秒，
   會讓 `min_ecc_s=0.5` 把正常動作判成 BOUNCING。

參數在 `config/defaults.yaml → engine.fsm.squat`（不在知識庫，理由見 `knowledge/README.md`）。

### T2.3 FSM 單元測試（2.0 h → 讀懂 0.5 h + 自己加 1 個 0.5 h）

```powershell
uv run python -m pytest tests/test_fsm.py -v          # 20 個；計畫書的 4 個在最上面
```

計畫書的 4 個測試**全部保留**，但每個訊號前面都加了 0.5 秒站姿（`lead_in()`）——理由在檔案開頭。
**作業**：自己寫一個「底部停太久（> max_rep_s）」以外的失敗情境，例如「站姿時有人走過去造成 0.3 秒 None」，確認不會誤算。

### T2.4 深蹲參數擬合（2.5 h）

**錄資料**（自己 + 2 位同學；每人至少 2 段）。標籤在錄的時候就給，不用事後標註：

```powershell
# 每段 10 下，第 3、6、9 下刻意只蹲一半（計畫書「每段含正常與刻意半程」）
uv run python -m coach --exercise squat --view lateral --subject s01 --condition pattern:FFHFFHFFHF
# 或分開錄
uv run python -m coach --exercise squat --view lateral --subject s02 --condition normal
uv run python -m coach --exercise squat --view lateral --subject s02 --condition half
```

> 受試者代號 `s01`、`s02`…；姓名對照表放 repo 外。同學的影片**不要**上傳雲端或放進 repo（W5 的同意書才涵蓋）。

**擬合**：

```powershell
uv run python tools/fit_fsm.py "$env:COACH_DATA_DIR\sessions\*_squat_*"
# → docs\devlog\w2_fit\fit_squat.json / .yaml / .png
```

| 看什麼 | 怎麼判斷 |
|---|---|
| `note: separable (gap X deg)` | 標準與半程的最低膝角分得開；`bottom_enter` 取中點 |
| `note: OVERLAP` | **比數字更重要的發現**：有人的「標準」比別人的「半程」還淺。寫進 devlog，W5 考慮個人化（`config/users/<uid>.yaml`） |
| `min_ecc_s` / `min_con_s` | 第 5 百分位 × 0.6；若 < 0.3 s 代表有人做得很快，確認是否真的是彈震 |

把 `.yaml` 片段貼進 `config/defaults.yaml` 的 `engine.fsm.squat`，**devlog 寫理由**（第 9 週會被問「為什麼是 95°」）。
擬合完用 Replay 確認新參數不會改壞舊錄檔（T2.8）。

### T2.5 SessionRecorder（3.0 h → 讀懂 1 h + 驗證 0.5 h）

`src/coach/recording/recorder.py`。從現在起，`--exercise` 有給就**每次都自動錄**（`--no-record` 可關）。

```
$env:COACH_DATA_DIR\sessions\2026-10-24_143211_s01_squat_lateral\
  meta.json      ← status: recording → complete；config 快照、相機實際設定、摘要、RIR
  tier1.npz      ← 逐幀原始姿態 + frame_idx + video_idx（-1 = 這幀影片沒寫進去）
  events.jsonl   ← FSM 事件
  video.mp4
```

結束時終端機會問 **RIR（0–5）**、**最後 3 下是否自發變形（y/n）**、備註。這三個欄位事後補不回來（補了會被標記 late）。

```powershell
uv run python tools/session_meta.py list                         # 所有錄檔一覽（status、次數、RIR）
uv run python tools/session_meta.py show <目錄名>
uv run python tools/session_meta.py set <目錄名> --condition half # 標籤錯了才用
```

格式規格（英文）：[`docs/en/recording_format.md`](en/recording_format.md)。

### T2.6 架機檢核器（3.5 h → 讀懂 0.5 h + 實機 1.5 h）

`src/coach/engine/setup_check.py`：六項 pass / fail / unknown；全部非 fail 並維持 1 秒才放行，放行瞬間**凍結視角**。

| 項目 | 實機測法（每項截圖 `s` 存證） | 期望 |
|---|---|---|
| 全身入鏡 | 走到腳踝出框 | `full_body ✗ out_of_frame` |
| 距離 | 走到離鏡頭 1 m | `distance ✗ too_close` |
| 水平 | 把相機/筆電歪約 15° | `level ✗ tilted`（站直時才量；蹲下時顯示 `?`） |
| 視角 | `--view lateral` 但正面站 | `view ✗ turn_more_sideways` |
| 光線 | 關燈只留螢幕光 | `lighting ✗ too_dark` |
| 他人 | 請同學走進畫面 | `single_person ✗ others_in_frame` |

**`num_poses: 2` 的延遲（請回報給我）**：「背景有人」需要 MediaPipe 偵測 2 人，可能增加延遲。

```powershell
uv run python -m coach --exercise squat --no-record                                    # 按 p，記 infer mean/p95
uv run python -m coach --exercise squat --no-record --set perception.tier1.num_poses=1 # 再按 p
```

infer p95 增加 > 8 ms → 告訴我，W3 量端到端延遲時一起決定（`num_poses=1` 時 `single_person` 永遠 pass，
清單上會照實顯示）。

### T2.7 除錯 UI（2.0 h → 實機 0.5 h）

架機階段：半透明人形引導框 + 右上角逐項清單 + "GET INTO POSITION"。計數階段：右下角 `有效 / 嘗試`、目前相位、最後一下的原因與節奏、
左下角膝角小圖（6 秒，閾值線，依相位著色）。鍵：`e`/`q`/`Esc` 結束這一組、`p` 延遲、`r` 濾波疊圖、`m` 鏡像、`s` 截圖。

---

## 3. 第 2 週驗收

| 項目 | 自動化（每次 push 跑） | 真人（您做） |
|---|---|---|
| 深蹲 10 下含 3 下半程：計數正確、半程被拒 | `tests/test_session_e2e.py::test_ten_squats_three_half_counted_and_recorded`、`tests/test_fsm.py::test_ten_reps_with_three_half` | `--condition pattern:FFHFFHFFHF` 錄一段，終端機印出 7 VALID + 3 INVALID HALF_REP；截圖 |
| 四個 FSM 單元測試通過 | `tests/test_fsm.py` 前 4 個 | — |
| 架機檢核拒絕太近/太暗/鏡頭歪 | `tests/test_setup_check.py` | §T2.6 表格，各一張截圖 |
| 每次跑都自動產生錄檔，meta.json 完整 | `tests/test_recorder.py`、e2e 測試檢查 meta.json 的必要欄位 | `session_meta.py list` 全部 `complete` |
| 側面站時 `can_diagnose("squat","SQ_VALGUS",…) == "off"` | `tests/test_view_contract.py::test_acceptance_side_view_valgus_off` | 側面放行後，終端機 `[setup] passed … view frozen at ~90 deg` |

```powershell
uv run python -m pytest -q
git add -A ; git commit -m "W2: features, FSM, recorder, setup validator, debug UI"
git tag -a w2-done -m "W2 acceptance passed" ; git push ; git push --tags
```

---

## 4. 兩項新增任務

### T2.8（新增）Replay-first 回歸測試（1.0 h）

**為什麼**：計畫書把 Replay 放在 W5，但 W2 擬合參數、W4 加偵測器時，您需要回答「這次改動有沒有改壞以前數對的錄檔？」
沒有 Replay 只能重新做一次深蹲——不可重現、也不公平。最小的 Replay（`source/replay.py`，80 行）已提前實作。

```powershell
# 用目前的參數重播某段錄檔（不會再錄一次）
uv run python -m coach --profile replay --headless --exercise squat --set source.replay.session="$env:COACH_DATA_DIR\sessions\<目錄>"
# 有影片時可看畫面（realtime 照原速）
uv run python -m coach --profile replay --exercise squat --set source.replay.session=<目錄> source.replay.with_video=true source.replay.realtime=true
```

**作業**：挑 3 段標籤明確的錄檔當「黃金錄檔」，在 devlog 記下它們的正確次數。之後每次改 FSM 參數或特徵，都重播這 3 段。
W5 會把這件事變成自動化的回歸測試；Colab 的 `01_colab_env_check.ipynb` Cell 6 則驗證**跨機器**結果一致。

### T2.9（新增）錄製協定與資料衛生（1.0 h）

**為什麼**：您從本週開始累積資料，而 repo 助教看得到。W5 的正式評測資料會沿用這裡定下的習慣；習慣錯了，到時候整批要重錄。

| 規則 | 做法 |
|---|---|
| 代號，不用姓名 | `--subject s01`；對照表放 `D:\proj\private\subjects.xlsx`（repo 外） |
| 錄的時候就標 | `--condition normal / half / pattern:… / error:SQ_VALGUS`；`--view` 照實際架設 |
| RIR 當下填 | 結束時的提示一定回答；忘了就用 `session_meta.py set`（會被標 late） |
| 錄檔不進 Git、不上雲 | 它們在 `COACH_DATA_DIR`（repo 外）；同學的錄檔在同意書含雲端條款前不上傳 |
| 每週備份 | `robocopy D:\proj\data E:\coach_data /MIR`（外接硬碟）——筆電壞掉是唯一無法補救的風險 |
| 壞掉的錄檔 | `meta.json` 的 `status` 不是 `complete` = 程式中途崩潰；`session_meta.py list` 會標出來，不要拿去擬合 |

---

## 5. 給 W3 的備忘

- 伏地挺身 FSM 的參數已預先放在 `engine.fsm.pushup`（`elbow_angle`），T3.1 只需擬合
- 棒式是 HoldFSM（不同的狀態機），`hip_angle` / `body_line_deg` 已就緒
- `features` 已經在 profiler 中（按 `p` 看 `features`、`fsm`、`setup`、`record` 四個新階段的耗時）
