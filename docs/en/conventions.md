# Coordinate and sign conventions (single source of truth)

> Chinese original: [`docs/conventions.md`](../conventions.md). If the two disagree, the Chinese page wins and this page is fixed.
>
> Every rule below is guarded by a test in `tests/`. Any code or document that conflicts with this page is wrong.

## 1. Left and right

| Convention | Meaning | Guarding test |
|---|---|---|
| `left` / `right` | Always the **subject's own** left/right (anatomical), never the screen's | `test_skeletons.py` |
| Input image | **Never flipped.** `RawFrame.bgr` is the raw camera orientation | `test_forward_axis_points_at_camera_when_facing_it` |
| Mirroring | Display only (`geometry.mirror_display`, on by default, like a mirror) | Visual: the left hand is blue and labelled L |

Why: MediaPipe decides left/right from image content. Flipping before inference swaps every `*_left`/`*_right`
pair, and everything still *looks* fine — until knee valgus is only ever detected on one side.

## 2. Coordinate frames

| Name | Origin | Axes | Unit | Source |
|---|---|---|---|---|
| Normalised image `kp2d` | top-left | x right, y down, divided by W and H | — | MediaPipe |
| Pixel image `kp2d_px()` | top-left | x right, y down, **isotropic** | px | `PoseFrame.kp2d_px()` |
| Camera / MediaPipe world `kp3d` | hip centre | x right, y down, z away from camera | ≈ m | MediaPipe world landmarks |
| Body (ISB) | hip centre | **X forward, Y up, Z right**, right-handed | m | `geometry.frames.body_frame` |

- **All 2D angles and distances use `kp2d_px()`.** In 16:9 normalised coordinates a 45° angle reads as 61° (`test_aspect_ratio_matters`).
- ISB = International Society of Biomechanics recommendation (Wu et al., 2002).
- The plan's T1.4 definition (`z = x × y` = back→front) is wrong: `cross(right, up)` points **backwards**. We use ISB: `forward = cross(up, right)`.

## 3. Angle signs

| Quantity | Zero means | Positive means | Range |
|---|---|---|---|
| Azimuth φ (view) | facing the camera | subject's front points to **image right** (camera sees their left side) | −180…180 |
| Roll | camera level | an upright torso leans **head-to-image-right** (camera rotated counter-clockwise) | — |
| `rotate2d(deg)` | — | **clockwise** on screen (y points down) | — |
| `torso_lean_deg` | torso vertical | deviation from vertical (unsigned) | 0…180 |
| `incline_deg` | shoulder–hip line horizontal | **shoulders above hips** (hands elevated) | −90…90 |
| `body_line_deg` | shoulder–hip–ankle collinear | **hips sag below the line**; negative = piked | −180…180 |
| `hip_knee_dy` | hip level with knee | **hip below knee** (thigh-length units) | ≈ −1…+0.5 |
| `heel_lift` | heel level with toe | **heel above toe** (foot-length units) | ≈ −0.3…+1 |

## 4. Time

- `RawFrame.ts`, `PoseFrame.ts`: `time.perf_counter()` seconds for cameras; video time `frame_idx / fps` for files.
- `FinePoseFrame.source_ts` (W8) is *which instant of the body* a result describes; latency and data age always use it.
- MediaPipe VIDEO mode needs strictly increasing integer-millisecond timestamps; the backend guarantees this.

## 5. Normalised scale

- Length-type features are divided by **torso length** (shoulder-mid to hip-mid), 5 s rolling median.
- One Euro filters in torso-length units, so `beta` is independent of resolution and distance.

## 6. Visibility

- Keypoints with `vis < filtering.min_visibility` (0.5) do not update the filter.
- Left/right fusion returns **None** when neither side is reliable; downstream must handle it. `nan_to_num` is forbidden.

## 7. Rep counting and recordings (W2)

| Convention | Meaning |
|---|---|
| Rep timing | eccentric = last time at top (≥ `top_enter`) → signal minimum; pause = time within minimum + 5°; concentric = minimum → back at ≥ `top_enter` |
| Counts | `reps_attempted` = every closed rep (valid or not); `reps_valid` = reps with no reasons; `RepResult.index` starts at 1 |
| Invalid reasons | `HALF_REP` / `BOUNCING` / `TOO_FAST` / `LOST_TRACKING` / `TIMEOUT` / posture-condition codes (`POSTURE_CODES` in `features/core.py`, e.g. `KNEE_BENT`) / violation codes (e.g. `SQ_VALGUS`); `LOST_TRACKING` only means no skeleton or a required joint not visible; tempo reasons are not added to a half rep |
| View freeze | φ at the instant the setup check passes is used for `can_diagnose` for the whole set; live φ is only a UI hint |
| Recording alignment | row i of `tier1.npz` ↔ frame `video_idx[i]` of `video.mp4` (−1 = not written). **Always align by integer index, never by float timestamps** |
| Plank timing (W3) | total = time in position after the hold started (HOLD or BROKEN); effective = HOLD with `body_line_deg` inside the band; unconfirmed brief excursions count neither as effective time nor as a break |
| Detection timing (W3) | `t_onset` = first frame over threshold; `t_confirm` = frame where it has stayed over for `confirm_ms`; the same detector stays silent for `cooldown_s` afterwards |
| `support_incline_deg` (W3) | elevation of the line from the foot contact to the hand contact; + = hands higher; ≈ 0 with hands and feet on the floor. **The knowledge base's "hands elevated 12–35°" means this**, not `incline_deg` (≈ 20° at the top of a floor push-up) |
