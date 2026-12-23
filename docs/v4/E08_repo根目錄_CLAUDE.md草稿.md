# E08 · repo 根目錄 `CLAUDE.md` 草稿

> 用法：**`0002-docs-…patch` 已經把下方內容建成 repo 根目錄的 `CLAUDE.md`**，並把 E 系列放進 `docs/v4/`、A/B 系列放進 `docs/handoff/`（`docs/**` 是 `linguist-documentation`，不影響語言條）。這份草稿留作對照；要改 `CLAUDE.md` 請直接改 repo 裡的檔案。

----- 開始 -----

# CLAUDE.md — coach (SPP Coach, Team 21)

## What this is
Single-camera bodyweight training coach: pick a variation card → voice setup guidance → camera-verified prescription (knobs K1–K4) → strict rep counting (RepFSM) → real-time safety cues (≤200 ms target) → bilingual (zh-TW/en). Course: I2P final project. Physical Demo: **2026-12-27**.

## Current work
Branch `v4` (= `V3` + PL_SAG fix + v4 features). The task list and designs are in `docs/v4/E00…E08` — **read `docs/v4/E00_v4任務總表_按實作順序.md` first** and do tasks in that order, one at a time.

## Hard rules
- **uv only** (no conda, no pip install into system): `uv sync --locked`, `uv run python -m …`. Python 3.11. If a dependency is added, run `uv lock` and say so.
- **PowerShell 7 only** (no WSL). `.ps1` files must be **UTF-8 with BOM**. Start programs with `python -m …`, not `.venv\Scripts\*.exe` (Smart App Control).
- No Docker.
- **No CJK string literals in `src/**/*.py`** (`tests/test_contracts.py` enforces). User-facing text goes to `i18n/{zh_TW,en}.yaml` or `knowledge/cues/{zh_TW,en}.yaml`, both languages, same keys.
- Thresholds go in `config/defaults.yaml` or `catalog/*.yaml`, not hard-coded.
- **The safety loop stays deterministic**: RepFSM, detectors, reflex cues must never depend on an LLM/VLM. LLM features are optional, have rule-based fallbacks, and validate output with a JSON schema.
- New risky features go behind `features.*` flags in `config/defaults.yaml`.
- Never commit: `data/`, `.env`, recordings, model weights, voice WAVs, certificates, `*serviceaccount*.json`. Do not add files to Git LFS.
- Keep Python ≥ 50% of the GitHub language bar: vendored JS goes under `src/coach/web/static/vendor/` (marked `linguist-vendored`); no front-end build step, no npm runtime dependency.

## Definition of done (every task)
1. `uv run python -m pytest -m "not camera and not model"` all green; `uv run ruff check src tests` clean.
2. New logic has tests (synthetic source or recorded fixtures; tests must not call a real Ollama).
3. Both languages work.
4. `git commit` on `v4` with a clear message, then `git tag v4-cpN` (N increments). **Do not push** — the user reviews and pushes.
5. Tell the user exactly what to test on real hardware (camera, phone, speaker, Ollama), in Traditional Chinese.

## Useful commands
```powershell
uv run python -m coach.web                                   # browser UI (http://127.0.0.1:8765; web.host/web.port in config)
uv run python -m coach --profile synthetic --variation sq_std --headless --no-audio --no-record
uv run python -m coach --variation pu_std --subject s01      # record a real set
uv run python tools/eval.py --help                           # ground truth, replay, reports
uv run python tools/setup_doctor.py --variation pu_std --seconds 30
uv sync --locked --group tts; uv run python -m coach.build cues   # synthesize voice (needs internet)
uv run python tools/check_model.py gemma3:4b                 # local Ollama check
```

## Map
- `catalog/` variation cards · `config/defaults.yaml` all thresholds · `knowledge/` muscles, view contract, cues, packs · `i18n/` UI text
- `src/coach/engine/` RepFSM (`fsm.py`), HoldFSM, BurpeeFSM, detectors, setup checks, prescription
- `src/coach/app/` pipeline, session (SetSession), engine_service, overlay, battle
- `src/coach/web/` FastAPI routes, templates, static JS, V3 AI (coach_analysis, workout_plan, ai_setup)
- `src/coach/recording/` recorder, replay, insights · `src/coach/sim/` synthetic rig · `tools/` CLI tools · `tests/`

## Communication
Reply to the user in **Traditional Chinese (Taiwan)**. Explain Git steps when they are involved. Point out important things the user did not ask about. Be honest about what was verified (synthetic vs real camera).

----- 結束 -----

---

## 給 Claude Code 的第一則開工訊息（貼在 Claude Code 裡）

```
請先讀 CLAUDE.md 與 docs/v4/E00_v4任務總表_按實作順序.md。
我已完成 T0.1–T0.3（v4 分支、PL_SAG 修正包、語音與 Ollama）。
請從 T0.4 開始，接著做 W1 spike（設計見 docs/v4/E01）。
每完成一個任務：跑全套測試與 ruff、commit、打 tag，然後用繁體中文告訴我要在 iPhone／筆電上測什麼，等我回報再做下一個。
```
