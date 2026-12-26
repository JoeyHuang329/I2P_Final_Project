# Change drills

Ten changes that somebody may ask for on the spot. Each one was really made, proven and undone on 2026-12-26 in a temporary copy of the project, and the outputs below are from those runs.

**How to practise**

1. Run the proof command (**before**).
2. Make the change, save, run the same command again (**after**).
3. Run the listed test files. Some tests describe the current value on purpose; those are named, and it is right that they fail until the test is changed too.
4. Undo: `git checkout -- <file>`, then run the proof once more.

No camera, voice or internet is needed: `tools/drill_proof.py` runs the real program code with a synthetic person. For most settings you can show the effect even without editing a file, for example:

```powershell
uv run python tools/drill_proof.py boss --set battle.hp_base=100
```

To see a change in the app, restart it (`uv run python -m coach.web`). Settings are read at the start; cards, plans' rules and pages come from the same files. If port 8765 is busy, close the old window first.

> Line numbers move. Search for the text in the "Find" column instead. The minutes are estimates for a person who has practised once.

| # | Topic | File | Minutes |
|---|---|---|---|
| 1 | Squat depth | `config/defaults.yaml` | 2 |
| 2 | Sagging hips warning | `config/defaults.yaml` | 2 |
| 3 | Boss HP | `config/defaults.yaml` | 1 |
| 4 | Cards in automatic plans | `config/defaults.yaml` | 2 |
| 5 | Explanation on screen | `config/defaults.yaml` | 2 |
| 6 | One more answer in the chat | `knowledge/goal_taxonomy.yaml` | 4 |
| 7 | Following the person again | `config/defaults.yaml` | 2 |
| 8 | Words of a voice cue | `knowledge/cues/*.yaml` | 4 |
| 9 | Beginner's dose (Python) | `src/coach/engine/standards.py` | 3 |
| 10 | Light check | `config/defaults.yaml` | 2 |

---

## 1. "A squat should be deeper before it counts."

- **Find**: `config/defaults.yaml`, under `fsm:` then `squat:`, the lines `bottom_enter: 95` and `bottom_exit: 105`.
- **Change**: 95 to **85** and 105 to **95**. Keep the 10 degree gap, otherwise trembling at the bottom makes the phase flicker. It is never counted twice: a rep ends only back at 165 degrees.
- **Why it works**: a rep counts only when the knee angle goes below `bottom_enter` (smaller angle = deeper). `sq_std` has no override of its own; `sq_chair`, `sq_wide` and `sq_split` do, in `catalog/squat.yaml`.
- **Proof**: `uv run python tools/drill_proof.py squat`

| Rep, lowest knee angle | Before (95) | After (85) |
|---|---|---|
| 77.0° | valid | valid |
| **92.4°** | **valid** | **HALF_REP** |
| 97.0° / 107.8° / 118.0° | HALF_REP | HALF_REP |
| 75.8° | valid | valid |
| Total | 3 of 6 | 2 of 6 |

- **Tests**: `uv run python -m pytest tests/test_fsm.py tests/test_golden.py tests/test_session_e2e.py tests/test_explain_card.py` — all pass; the synthetic full reps are deeper than 85°.

## 2. "Warn earlier when the hips sag in the plank."

- **Find**: `config/defaults.yaml`, under `PL_SAG:`, the line `thresholds: {max_deg: 8.0}`.
- **Change**: 8.0 to **5.0**. (To make it react faster instead, lower `confirm_ms: 80` above it.)
- **Proof**: `uv run python tools/drill_proof.py sag`

| Sag | Before (8) | After (5) |
|---|---|---|
| 6° and 7° | silent | **warning** |
| 10°, 12°, 15° | warning | warning |

- **Say also**: a lower limit gives more false alarms, because measured angles are a little noisy.
- **Tests**: `tests/test_detectors.py tests/test_session_e2e.py` — all pass.

## 3. "The boss is too easy."

- **Find**: `config/defaults.yaml`, `battle:`, `hp_base: 40`.
- **Change**: 40 to **100**. `hp_per_level` changes how fast it grows.
- **Proof**: `uv run python tools/drill_proof.py boss` — before `[60, 80, 100, 120, 140]`, after `[120, 140, 160, 180, 200]`.
- **In the app**: open any exercise and choose Boss Battle. Only valid reps do damage (`blow` in `app/battle.py`).
- **Tests**: `tests/test_battle.py tests/test_match.py` — all pass.

## 4. "Do not put the standard push-up into automatic plans."

- **Find**: `config/defaults.yaml`, `plan_exclude: [lr_double, ...`.
- **Change**: add **`pu_std,`** at the start of the list.
- **Proof**: `uv run python tools/drill_proof.py menu` — before: 15 of 22 cards, every day has `pu_std`; after: 14 of 22 cards, every day has `pu_wall` instead.
- **In the app**: `/planner`, experience "Regular exerciser", without local AI. The card can still be practised from its own page, now marked as being tested.
- **Tests**: `tests/test_workout_plan.py tests/test_goal_chat.py` — all pass.

## 5. "I cannot read the explanation in time."

- **Find**: `config/defaults.yaml`, `ui:`, `explain_card_s: 4.0`.
- **Change**: 4.0 to **8.0**.
- **Proof**: `uv run python tools/drill_proof.py card` — before 4.0 s, after 8.0 s on screen.
- **Say also**: the card disappears earlier when the next rep starts, so the difference is visible only when you pause after an invalid rep.
- **Tests**: `tests/test_explain_card.py` — `test_card_expires_without_a_next_rep` fails as expected; it checks the 4 seconds.

## 6. "The chat should also offer the whole front of the upper body."

- **Find**: `knowledge/goal_taxonomy.yaml`, `arms:`, the options under `clarify:`. Look for the line with `id: both`.
- **Change**: insert this above it, with the same indentation:

```yaml
        - {id: upper, zh_TW: 整個上半身前側, en: Whole front of the upper body, muscles: [chest, triceps, front_delts],
           keywords: {zh_TW: [上半身前側], en: [upper body]}}
```

- **Rules**: the muscle ids must exist in `knowledge/muscles.yaml`, and both languages are required. Which cards train those muscles is worked out by the program.
- **Proof**: `uv run python tools/drill_proof.py words "想練上半身前側"` — before: `heard ...: {}`; after: `heard ...: {'targets': ['arms.upper']}` and the new button in the list.
- **In the app**: `uv run python -m coach.web --set features.goal_chat=true`, then `/coach-chat`, and press "Arms and shoulders".
- **Tests**: `tests/test_goal_taxonomy.py tests/test_goal_chat.py` — all pass.

## 7. "When I lie down at the start, it takes a moment to follow me again."

- **Find**: `config/defaults.yaml`, `relock_after_s: 1.5`.
- **Change**: to **5.0** for the drill (longer is easier to see); a real request would be shorter, for example 0.8.
- **Proof**: `uv run python tools/drill_proof.py relock` — before 1.6 s, after 5.1 s.
- **Say also**: it only applies before the first rep and only when exactly one person is in view. After that the program never switches to another person on its own.
- **Tests**: `tests/test_subject_lock.py` — all pass.

## 8. "Say it differently."

- **Find**: `cue_sq_shallow` in `knowledge/cues/zh_TW.yaml` **and** `knowledge/cues/en.yaml`.
- **Change**: 再蹲低一點 to **再低一點點**, and "Go a little deeper" to **"A bit lower"**.
- **Proof**: `uv run python tools/drill_proof.py cue` shows the new words in both languages and the state of the recorded voice.
- **Then record it again** (needs internet): `uv sync --locked --group tts; uv run python -m coach.build cues`. Until then the app plays only a beep for this cue: the file belongs to the old words, and the program checks that. **Do this step at home, not in front of the judges.** *(The recording step was not run in the drill.)*
- **Tests**: `tests/test_cues.py tests/test_contracts.py` — all pass. Safety cues must stay short (`tests/test_cues.py` checks the length).

## 9. "Beginners should start with 6 reps." (Python)

- **Find**: `src/coach/engine/standards.py`, `def default_dose`, last line `return 5 if beginner else 8`.
- **Change**: 5 to **6**.
- **Proof**: `uv run python tools/drill_proof.py dose` — before `squat: 5, pushup: 5, leg_raise: 5`, after 6 each; plank, jacks and burpees have their own lines.
- **Say also**: this one function is used by the weekly plan, the chat and the first personal standard. A language model never sets the dose.
- **Tests**: `tests/test_standards.py tests/test_workout_plan.py tests/test_goal_chat.py` — `test_the_plan_uses_the_standard_and_the_first_dose_becomes_it` fails as expected; it contains the old dose.

## 10. "It should refuse to start when the room is darker."

- **Find**: `config/defaults.yaml`, `setup:`, `min_luma: 45`.
- **Change**: 45 to **65** (brightness of the area around the person, 0 to 255).
- **Proof**: `uv run python tools/drill_proof.py light`

| Brightness | Before (45) | After (65) |
|---|---|---|
| 30, 40 | fail | fail |
| 50, 60 | pass | **fail** |
| 70, 90 | pass | pass |

- **With a camera**: `uv run python tools/setup_doctor.py --variation sq_std --seconds 30`, then switch the light off.
- **Tests**: `tests/test_setup_check.py` — `test_lighting_and_steady_are_separate_checks` fails as expected; it uses a brightness between the two values.

---

## If something goes wrong

| What you see | Reason | Do this |
|---|---|---|
| `ConfigError` or `Extra inputs are not permitted` | wrong indentation or a misspelled name in the YAML | `git diff`, compare with the lines around it |
| The app behaves as before | it was not restarted, or a card overrides the value | restart; look for `fsm_overrides` in `catalog/` |
| `tests/test_defaults_unchanged.py` fails | it compares with a snapshot of the defaults | expected when a default value changes a page |
| You are lost | | `git status`, then `git checkout -- <file>` |
