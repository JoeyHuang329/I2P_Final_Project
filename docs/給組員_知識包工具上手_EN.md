# Knowledge-pack tooling: quick start for the knowledge-pipeline teammate

> 2026-11-22 · Addendum to `07_Knowledge_Pack_Spec_EN.md` (v1.0). The validator, merge rules and JSON Schema
> described in 07 are now **implemented** and in the repo, ahead of the 11/26 schema freeze.
> Please send questions or schema change requests **before 11/26**; after that only typo fixes.

---

## 1. Get the repo running (10 minutes)

We use **uv** (not conda, not pip). It works on Windows, macOS, Linux and Colab.

```bash
# Windows (PowerShell): winget install --id astral-sh.uv -e
# macOS / Linux:        curl -LsSf https://astral.sh/uv/install.sh | sh
# Colab:                !pip install uv
git clone https://github.com/JoeyHuang329/I2P_Final_Project.git coach
cd coach
git switch v1
uv sync --locked
uv run python -m coach.kb validate knowledge/packs/vanilla_v0.yaml    # first line: OK
```

Your pipeline's own dependencies go in a separate dependency group so they never touch the app's runtime:

```bash
uv add --group kb google-genai          # example; use whatever your pipeline needs
uv run --group kb python -m kb_pipeline ...
```

## 2. The three commands

| Command | What it does |
|---|---|
| `uv run python -m coach.kb validate <pack.yaml> [...]` | Hard failures → exit code 1 (CI blocks the PR). Warnings are printed, exit 0 |
| `uv run python -m coach.kb diff <pack.yaml>` | Markdown table of every muscle role/basis that differs from the vanilla pack, the variations you did not cover, and the conflicts that would mark a card *pending* |
| `uv run python -m coach.kb schema --json` | JSON Schema of a pack (Pydantic). Feed it to your LLM for structured output |

Two worked examples live in `knowledge/packs/_fixtures/`:

- `teammate_ok.yaml` — a valid pack: one reviewed variation that overrides vanilla, one draft that does not, one deliberate conflict
- `bad_pack.yaml` — one example of **every** hard failure, with comments. Run `validate` on it to see the messages

Files in `_fixtures/` are never loaded by the app.

## 3. Where your pack goes and how it is merged

1. Put it at `knowledge/packs/<your_pack_id>.yaml` (id: `[a-z0-9_]+`, e.g. `teammate_2026w9`)
2. Open a PR to `v1`. CI runs the validator on every file in `knowledge/packs/`
3. The author reviews your entries (`review.status: reviewed`, `reviewer`, `date`)
4. Field-level merge (07 §10), per field (`names`, `muscles`, `how_to`, `common_errors`, `cautions`):
   **your reviewed > vanilla reviewed > vanilla draft**. Your *draft* entries never appear in the app.
5. If your reviewed muscle roles disagree with a vanilla entry whose basis is `emg`, the card is marked
   **pending** and both versions stay visible in the `diff` report until the author resolves it.

## 4. Rules added or clarified since 07 v1.0

| Rule | Severity | Why |
|---|---|---|
| A variation may only reference **existing** cue IDs (`knowledge/cues/*.yaml`). New cues go under `proposals:` | Hard | A new cue needs new voice synthesis and a catalog change on the app side |
| `intro_cue`, `exercise` and any camera-side field (`knobs`, `view`, ranges, thresholds) are **not** allowed in a pack | Hard (schema) | They belong to the app's catalog (07 §3.2). Write range disagreements in `review.notes` |
| `zh_TW` text containing Simplified-only characters | Hard | The list is in `knowledge/kb_rules.yaml` (only characters whose Traditional form differs) |
| Medical claims (`cure`, `treat`, `diagnose`, 治好, 治療, 診斷 …) | Hard | 07 §3.2 |
| `isolate`, `only trains`, 只練, 孤立 | Warning | Use "uses … more than the standard version" |
| Reflex cue: ≤ 12 Chinese characters (punctuation not counted), ≤ 8 English words | Hard | Must be spoken in about 1.5 s |
| Cognitive cue: ≤ 40 characters / 25 words | Warning | — |
| `quote` ≤ 25 words, `summary` ≤ 60 words (Chinese counted per character) | Hard | Copyright; paraphrase instead |
| Video source without `locator` (timestamp) | Warning | Needed for the citation-validity check (07 §8) |
| `review.status: reviewed` without `reviewer` | Warning | — |

## 5. What the vanilla pack looks like today

`validate` on `vanilla_v0.yaml`: **0 hard failures, 32 warnings**:

- 23 × "primary muscle with a single source"
- most `basis: practice` claims cite `a_draft` (the project's own draft), not an external source
- a few cognitive cues longer than the soft limit

That is exactly where your pipeline adds the most value.

## 6. Suggested priorities (highest value first)

1. **Every `primary` muscle with `basis: practice`**: find at least one external source (paper, guideline,
   or a reputable coaching video with a timestamp). If a paper exists, upgrade the basis to `biomech` or `emg`
2. **Every `primary` muscle with a single source**: add a second, independent one
3. **`cautions` and `common_errors`** that currently cite `a_draft`: replace with real sources
4. The 13 MVP variations first (07 §5); `pu_decline`, `sq_narrow`, `pl_leglift` after that
5. Report the four quality numbers of 07 §8. The author's accepted / edited / rejected counts come from the
   review step, so you only need citation validity, agreement with literature, and contradictions

## 7. How your work shows up in the app

The card page has a "Which muscles?" panel: each muscle with its role (dark red = main, light red = also used),
its evidence level (EMG study / mechanics / coaching practice; practice is drawn with a dashed outline),
and the titles and links of the sources. A *draft* card shows a yellow "draft" tag, a *pending* card a red tag.

## 8. Dates

| Date | |
|---|---|
| **11/24** | You receive 07 + this guide + repo access |
| 11/26 | Schema frozen (07 v1.1 adds §4 above) |
| 12/03 | First pack (13 MVP variations) as a PR to `v1` |
| 12/06 | Final merge; `kb_pipeline/` code and README; quality numbers |
