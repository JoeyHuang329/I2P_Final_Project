# Session recording format (schema_ver 1)

> Written by `coach.recording.recorder.SessionRecorder`, read by `coach.recording.session_io.load_session`.
> Consumers: `ReplaySource`/`ReplayBackend` (W2, extended in W5), `tools/fit_fsm.py` (T2.4), the W8 Colab offline tier.
> Any change to this format **must** bump `SCHEMA_VER` and update this page; `load_session` refuses unknown versions.

## Directory

```
$COACH_DATA_DIR/sessions/<YYYY-MM-DD_HHMMSS>_<subject>_<exercise>_<view>/
  meta.json      session metadata, full config snapshot, summary, self-reports
  tier1.npz      per-frame raw (unfiltered) pose + alignment indices
  events.jsonl   FSM / hold events, detections and audio cue dispatches (W3)
  video.mp4      raw camera frames (not mirrored, no overlay); optional
```

Recordings live **outside the repository** (`COACH_DATA_DIR`) and are never committed.

## meta.json

Written once at start with `status: "recording"`, atomically rewritten at the end with `status: "complete"`.
A directory whose status is still `recording` came from a crashed run — do not use it for fitting or evaluation.

| Key | Type | Notes |
|---|---|---|
| `schema_ver` | int | currently 1 |
| `status` | `"recording"` \| `"complete"` | |
| `recorded_at` | ISO-8601 with offset | local time |
| `app_version` | str | `0.3.0+g<sha>[.dirty]` |
| `lang` | `"zh_TW"` \| `"en"` | language at the start of the set (W3) |
| `audio` | object \| null | output device description, voice-cache engine, number of missing/stale cues (W3) |
| `session` | object | `exercise`, `view`, `subject_id`, `condition`, `equipment`, `notes` (from CLI / config) |
| `source` | object | `name`, `fps`, `width`, `height`, `camera` (the camera attempt that actually opened: index, API, negotiated size/fps/FOURCC, open time) |
| `perception_caps` | list[str] | e.g. `["kp2d", "kp3d"]` |
| `calibration_at_start` / `calibration` | object \| null | standing calibration (roll, gravity) at start / end |
| `config_snapshot` | object | the **fully merged** config used for this run |
| `summary` | object | `reps_valid`, `reps_attempted`, `reps[]`, `invalid_reasons`, `setup_passed_at`, `frozen_view`, `duration_s` |
| `stats` | object | `frames`, `frames_with_pose`, `video_frames`, `video_dropped`, `events`, `events_overflow`, `wall_s`, `video_fps_nominal` |
| `camera_drops` | int | frames skipped by the capture thread (main loop too slow) |
| `rir` | int 0–5 \| null | self-rated reps in reserve, asked when the set ends |
| `spontaneous_decline_last3` | bool \| null | did form decline in the last 3 reps without instruction |
| `notes_post` | str | optional free text at the end |
| `rir_entered_late`, `rir_entered_at` | bool, str | set by `tools/session_meta.py` when RIR is filled in afterwards |

### `session.condition` (labels for fitting)

| Value | Meaning |
|---|---|
| `normal` | every rep is a full, standard rep |
| `half` | every rep is a deliberate partial rep |
| `pattern:FFHFFHFFHF` | rep k follows letter k (`F` full, `H` half) |
| `error:<CODE>` | deliberate fault, e.g. `error:SQ_VALGUS` (W4) |

Labels describe **what the subject was instructed to do**, not what the rule engine decided, to avoid circular evaluation.

## tier1.npz

`n` = number of frames processed, `K` = joints of the skeleton (33 for MediaPipe).

| Array | dtype | shape | Notes |
|---|---|---|---|
| `schema_ver` | int | () | |
| `skeleton` | str | () | e.g. `mediapipe33` |
| `image_wh` | int32 | (2,) | |
| `ts` | float64 | (n,) | source timestamp (s) |
| `frame_idx` | int64 | (n,) | capture-side sequence number (gaps = dropped by the main loop) |
| `video_idx` | int64 | (n,) | frame number in `video.mp4`, **−1 if this frame was not written** |
| `ok` | bool | (n,) | a person was detected |
| `kp2d` | float32 | (n, K, 2) | normalised image coordinates, **raw (unfiltered)** |
| `vis` | float32 | (n, K) | visibility 0–1 |
| `kp3d` | float32 | (n, K, 3) | MediaPipe world (m), NaN when `has_kp3d` is false |
| `has_kp3d` | bool | (n,) | |
| `n_persons` | int16 | (n,) | people detected in the frame (needs `num_poses ≥ 2` to exceed 1) |

Raw, not filtered: replay re-runs filtering, features and the FSM with the *current* config, which is the point of
Replay-first development.

**Alignment rule.** Join `tier1.npz` to `video.mp4` with `video_idx`, never with float timestamps. This resolves the
frame-misalignment and float-key issues noted for the W8 offline tier (Appendix C §4.1, §6.1).

## events.jsonl

One JSON object per line, in emission order (events that overflowed the queue are appended at finalisation — still
ordered by `t` within each group):

```json
{"kind": "phase", "t": 1.0, "from": "SETUP_CHECK", "to": "COUNTING"}
{"kind": "phase", "t": 3.07, "from": "TOP", "to": "DESCEND"}
{"kind": "rep", "t": 4.43, "rep": {"index": 1, "valid": true, "reasons": [], "t_start": 1.97,
  "t_end": 4.43, "t_min": 3.23, "rom_min": 75.4, "rom_max": 178.1, "ecc_s": 1.26,
  "pause_s": 0.37, "con_s": 1.2, "violations": []}}
```

Added in W3 (still `schema_ver` 1 — new kinds only, nothing changed):

```json
{"kind": "phase", "t": 1.63, "from": "SETUP", "to": "HOLD"}
{"kind": "hold_break", "t": 5.0, "info": {"index": 1, "reason": "SAG", "t_start": 5.0, "t_end": null, "peak": 14.6}}
{"kind": "detection", "t": 5.1, "info": {"code": "PL_SAG", "level": "L0", "value": 14.5, "threshold": 10.0,
  "severity": 0.45, "confidence": 0.47, "view_mode": "degraded", "t_onset": 5.0, "t_confirm": 5.1,
  "t_decided": 1478.30, "cue": "cue_pl_sag", "tier": 1}}
{"kind": "cue", "cue_id": "cue_pl_sag", "code": "PL_SAG", "level": "L0", "lang": "zh_TW", "full_voice": true,
  "t_frame": 5.1, "t_decided": 1478.30, "t_request": 1478.30, "t_first_write": 1478.31,
  "dac_delay_s": 0.021, "outcome": "played", "samplerate": 48000, "blocksize": 256, "hostapi": "Windows WASAPI"}
```

Added in v4 X1: `rep` events carry `explain`, next to `rep` (older recordings lack it; a replay computes it again):

```json
{"kind": "rep", "t": 9.1, "rep": {"index": 2, "valid": false, "reasons": ["KNEE_BENT"], "...": "..."},
 "explain": {"index": 2, "valid": false, "signal": "leg_raise_single", "progress": null, "findings": [
   {"code": "KNEE_BENT", "joint": "knee_left", "measured": 134.2, "limit": 145.0, "delta": -10.8, "unit": "deg",
    "t": 8.9, "key_ts": [8.1, 8.5, 9.1], "text_key": "explain.KNEE_BENT", "status": null}]}}
```

Added in v4 BG2: `summary.trailing` = index of the last attempt when it was a tracking loss right before the user ended
a free practice set. `summary.reps_attempted` and `invalid_reasons` leave it out; the `rep` event stays as it was.

Added in v4 SK1, only when the admin skipped the setup checks (the summary then has `setup_skipped: true`):

```json
{"kind": "setup_skipped", "t": 3.2, "info": {"state": "setup", "failed": ["view"], "knobs": ["width"]}}
```

`delta` = `measured - limit`. A valid rep has one `VALID` finding with its margin.
`progress` (0-1, v4 C1) = how much of the required range was reached; `null` when the rep was not measured to the end. Recordings made before X1 use
`LOST_TRACKING` for posture conditions too, so do not compare that code across the two.

| Field | Clock |
|---|---|
| `t`, `t_onset`, `t_confirm`, `t_frame` | source timestamp: `perf_counter` at frame grab for cameras, video time for files and replays |
| `t_decided`, `t_request`, `t_first_write` | `perf_counter` of the live process |

For camera sessions both clocks are the same, so `tools/latency_report.py` can subtract them; for synthetic or
replayed sessions only differences within each clock are meaningful.

`cue.outcome`: `played` (first sample written to the driver), `null` (no audio device / headless), `muted`,
`replaced` (a queued cue superseded before it played). A played cue later interrupted by a higher-priority one
carries `preempted_at`.

## Writer guarantees

- `add()` never blocks the main loop: frames and events use `put_nowait`.
- A dropped video frame is recorded as `video_idx = -1` and counted in `stats.video_dropped`.
- Events are never dropped: if the queue is full they are buffered in memory and written at `finalize()`.
- The video FPS is the source's actual FPS, not a hard-coded 30.
