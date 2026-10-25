# data/（不進 Git）

實際位置由使用者環境變數 `COACH_DATA_DIR` 決定（建議 `D:\proj\data`）；沒設時才用 repo 內的這個資料夾。

| 子資料夾 | 產生者 | 內容 |
|---|---|---|
| `clips/` | `tools/record_clip.py` | W0–W1 的原始影片（W2 起改由 SessionRecorder 寫 `sessions/`） |
| `sessions/` | `uv run python -m coach --exercise …`（W2 起每次自動） | 每組一個資料夾：`meta.json`、`tier1.npz`、`events.jsonl`、`video.mp4`（格式：`docs/en/recording_format.md`） |
| `cache/audio/<lang>/` | `tools/synth_cues.py` | 反射軌語音 WAV + `manifest.json`（W3） |
| `calib/` | `uv run python -m coach` 按 c | `last_standing.json` 站立校準 |
| `traces/` | `uv run python -m coach --log-csv` | 逐幀紀錄（轉圈測試等） |
| `screens/` | 即時視窗按 s | 截圖 |
| `bench/` | `tools/make_bench_file.py` | T0.5 的 50 MB 測試檔 |

備份：見 `docs/setup/03_git_github.md` §7。含受試者影像的資料永遠不要放進 repo 或公開雲端資料夾。
