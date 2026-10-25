# coach — 單鏡頭徒手訓練教練

[English](README.md)

> 狀態：**第 3 週**（版本 0.3.0）。W0–W2 地基（幾何、深蹲計數、架機檢核、錄檔、Replay）+ W3：伏地挺身（含姿勢閘門）、
> 棒式計時（HoldFSM：總時間／有效時間）、中英雙語畫面與 cue 庫、預合成反射語音與低延遲音訊、第一個 L0 偵測器（棒式塌腰）、
> 延遲量測工具。其餘偵測器在 W4、處方在 W6。

## 30 秒上手（Windows PowerShell）

```powershell
# 第一次：安裝工具、設定環境變數、建 .venv、下載模型、跑測試（跑完開新終端機）
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1

uv run python -m pytest -q                                             # 約 260 個測試、40 秒，不需要相機
uv run python -m coach --print-config                                  # 合併後的設定（含套用了哪幾層）
uv run python -m coach                                                 # W1：骨架 + 方位角 + 膝角（c 校準、p 延遲）
uv run python -m coach --exercise squat --view lateral --subject s01   # W2：架機檢核 → 計數 → 自動錄檔
uv run python -m coach --exercise plank --view lateral                 # W3：棒式計時 + 塌腰語音提醒（l 切換語言）
uv run python tools/synth_cues.py --lang all --engine sapi             # W3：建立語音快取（一次）
uv run python -m coach --profile synthetic --exercise pushup           # 沒有相機也能跑（合成骨架，已知真值）
```

**一律 `uv run python -m …`**，不要 `uv run pytest` / `uv run coach`——Smart App Control 會擋未簽章的啟動器
（[06_windows_troubleshooting.md](docs/setup/06_windows_troubleshooting.md)）。

| 文件 | 內容 |
|---|---|
| [`docs/setup/00_overview.md`](docs/setup/00_overview.md) | 環境建置（00–07；07 = 音訊與語音合成） |
| [`docs/runbook_w3.md`](docs/runbook_w3.md) | **本週照著做**：W0–W2 回補清單 + T3.0–T3.7 + 驗收 |
| [`docs/runbook_w2.md`](docs/runbook_w2.md) | W2 |
| [`docs/runbook_w0_w1.md`](docs/runbook_w0_w1.md) | W0–W1 |
| [`docs/NEEDS_FROM_YOU_v3.md`](docs/NEEDS_FROM_YOU_v3.md) | 我需要您提供的東西、暫代值、與計畫書的差異 |
| [`docs/conventions.md`](docs/conventions.md) | 座標與符號約定（唯一版本） |
| [`CHANGELOG.md`](CHANGELOG.md) | 版本紀錄 |
| `docs/en/` | 重要文件的英文版（quickstart、conventions、recording format） |

## 第 0–3 週做了什麼

| 計畫任務 | 對應程式 | 驗收方式 |
|---|---|---|
| T0.1–T0.6 | `tools/smoke_test.py`、`audio_latency.py`、`notebooks/00_smoke.ipynb` | `docs/devlog/` 的 JSON |
| **T0.7（新增）** 可重現性 | `fetch_models.py`、`env_report.py`、CI | Windows + Linux CI |
| T1.1–T1.7 | `core/`、`perception/`、`filtering/`、`geometry/` | 契約與幾何測試 |
| **T1.8（新增）** 合成真值測試台 | `sim/rig.py`、`docs/conventions.md` | 有真值的幾何測試 |
| **W1 修正** SAC、相機備援 | `tools/setup/*.ps1`、`source/camera.py`、`tools/camera_probe.py` | `tests/test_camera_open.py` |
| T2.1 特徵層 | `features/core.py` | `tests/test_features.py` |
| T2.2–T2.3 FSM + 單元測試 | `engine/fsm.py` | `tests/test_fsm.py`（20 個） |
| T2.4 參數擬合 | `tools/fit_fsm.py` | `docs/devlog/w2_fit/` |
| T2.5 SessionRecorder | `recording/` | `tests/test_recorder.py` |
| T2.6 架機檢核器 | `engine/setup_check.py` | `tests/test_setup_check.py` |
| T2.7 除錯 UI | `app/overlay.py` | `tests/test_overlay.py` |
| **T2.8（新增）** Replay-first 回歸 | `source/replay.py` | `tests/test_session_e2e.py` |
| **T2.9（新增）** 錄製協定與資料衛生 | `tools/session_meta.py`、runbook_w2 §4 | — |
| T3.1 伏地挺身 + 姿勢閘門 | `engine/fsm.py`、`features/core.py` | `tests/test_session_e2e.py` |
| T3.2 棒式 HoldFSM | `engine/hold.py` | `tests/test_hold.py` |
| T3.3 i18n + cue 庫 | `i18n/`、`knowledge/cues/`、`i18n.py`、`app/text.py` | `tests/test_cues.py`、`test_overlay.py` |
| T3.4 預合成語音 | `tools/synth_cues.py`、`audio/bank.py` | `tests/test_audio.py` |
| T3.5 音訊引擎 | `audio/engine.py`、`tools/audio_check.py` | `tests/test_audio.py` |
| T3.6 高速攝影延遲 | `tools/latency_report.py`、`latency_hs.py`、`--flash` | `docs/devlog/w3_latency/` |
| T3.7 第一個 L0 偵測器（棒式塌腰） | `engine/detectors/` | `tests/test_detectors.py` |
| **（新增）** 黃金錄檔回歸 | `tools/golden.py`、`tests/data/golden/` | `tests/test_golden.py` |

## 目錄

```
config/            defaults.yaml + profiles/（laptop_demo, gpu_full, headless_eval, synthetic, replay）
knowledge/         view_contract.yaml（W2）、cues/（W3）；W6 動作知識
i18n/              畫面字串（zh_TW、en）
src/coach/
  core/            registry, config, profiler, capabilities, paths, version
  perception/      PoseFrame、具名索引、模型、tier1/
  source/          camera（API/index 自動備援）/ video / synthetic / replay
  filtering/       One Euro
  geometry/        angles, frames（ISB）, scale, calibration, view
  features/        具名、可回 None 的特徵
  engine/          RepFSM、HoldFSM、detectors/、架機檢核、視角合約
  audio/           WAV 工具、語音庫、低延遲播放
  recording/       SessionRecorder、讀檔
  sim/             合成骨架測試台
  app/             pipeline（不做 I/O）, session, live（視窗）, overlay
tools/             量測、驗收、維護工具；setup/*.ps1
notebooks/         Colab（研究工具，不屬於產品）
tests/             pytest
docs/              setup/、en/、runbook、conventions、study/、devlog/
data/  models/     不進 Git（只有 README 與 models.lock.json）
```

## 隱私

錄檔寫在 repo 外的 `COACH_DATA_DIR`，永不 commit；受試者一律用代號（`s01`…）。repo 雖為 private，助教看得到。

## 授權

課程專案。第三方：MediaPipe（Apache-2.0）、OpenCV contrib（Apache-2.0）、Pillow（MIT-CMU）、sounddevice／PortAudio（MIT）。
僅建置期：edge-tts（微軟線上服務的非官方用戶端；課程可行，商業化須更換）、Kokoro（Apache-2.0）。
