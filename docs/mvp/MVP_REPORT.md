# MVP evaluation report (generated)

Generated 2026-11-23 02:32 from commit `14fbb7c` by `tools/eval.py report`. Do not edit by hand: re-run after each recording batch.

Ground truth: `ground_truth.csv` — 0 recordings listed, 0 with rep counts, 0 with fault labels, 0 with knob truth.

## Summary against the mentor promises

| promise | measure | target | result |
|---|---|---|---|
| Safety warning | confirm→sound p95 (ms) | ≤ 200 | ⟨TBD⟩ |
| Safety warning | warnings within 200 ms | ≥ 0.95 | ⟨TBD⟩ |
| Safety warning | per-rep recall (PU_SAG / SQ_VALGUS) | ≥ 0.8 | ⟨TBD⟩ / ⟨TBD⟩ |
| Bilingual voice | cue texts zh_TW / en | equal sets | 97 / 97 ✓ |
| Bilingual voice | synthesized WAVs ok zh_TW / en | all | ⟨TBD⟩ / ⟨TBD⟩ |
| Bilingual voice | listener intelligibility (5-pt) | ≥ 4 | ⟨TBD⟩ |
| Counting | exact valid count per set | ≥ 0.8 | ⟨TBD⟩ |
| Counting | rep error rate | ≤ 0.1 | ⟨TBD⟩ |
| Prescription | prescription confirmed | ≥ 0.9 | ⟨TBD⟩ |
| Prescription | time to confirm p50 (s) | ≤ 5 | ⟨TBD⟩ |
| Prescription | incline within ±5° | ≥ 0.8 | ⟨TBD⟩ |
| Prescription | width within ±0.15 | ≥ 0.8 | ⟨TBD⟩ |

Targets were fixed before any real data was collected (decision I-5, docs/devlog/v1_pack_c.md); do not move them after seeing results.

## 1. Safety warnings

See [eval/safety.md](eval/safety.md).

| code | TP | FP | FN | precision | recall |
|---|---|---|---|---|---|
| ⟨TBD⟩ |  |  |  |  |  |

confirm→sound: n=0, p50=⟨TBD⟩ ms, p95=⟨TBD⟩ ms, max=⟨TBD⟩ ms. High-speed camera end-to-end (tools/latency_hs.py): ⟨TBD⟩ ms.

## 2. Bilingual voice

|  | zh_TW | en |
|---|---|---|
| cue texts | 97 | 97 |
| ok | ⟨TBD⟩ | ⟨TBD⟩ |
| missing | ⟨TBD⟩ | ⟨TBD⟩ |
| stale | ⟨TBD⟩ | ⟨TBD⟩ |
| corrupt | ⟨TBD⟩ | ⟨TBD⟩ |
| too_long | ⟨TBD⟩ | ⟨TBD⟩ |
| TTS engine | ⟨TBD⟩ | ⟨TBD⟩ |

Live sets by language: ⟨TBD⟩. Cues in camera sets: 0, dropped: 0. request→first write p50 across sets: ⟨TBD⟩ ms; DAC p50: ⟨TBD⟩ ms.

Listener check (2 listeners × 20 random cues, 5-point intelligibility): zh_TW ⟨TBD⟩, en ⟨TBD⟩.

## 3. Counting

See [eval/counting.md](eval/counting.md) and `eval/figs/`.

| card | sets | exact valid | MAE | error rate |
|---|---|---|---|---|
| ⟨TBD⟩ |  |  |  |  |

## 4. Prescription loop (4 knobs)

See [eval/prescription.md](eval/prescription.md).

| knob | n | mean |error| | bias | within tolerance |
|---|---|---|---|---|
| ⟨TBD⟩ |  |  |  |  |

K3 (ROM) and K4 (tempo) are checked per rep; their compliance is in the counting sessions' prescription summaries (mean ⟨TBD⟩).

## 5. Software quality

pytest: ⟨TBD⟩ (run `tools/eval.py report --junit build/junit.xml`).

## 6. Threats to validity

* One subject (171 cm), one room, one laptop camera; results do not generalise to other bodies yet.
* Ground truth is labelled by the same person who performed the reps.
* Replay uses the recorded skeletons, so it measures the engine, not MediaPipe on new video.
* Additional notes: ⟨TBD⟩

