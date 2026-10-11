# models/

放模型檔的地方。`.task` / `.onnx` 等二進位**不進 Git**，只有 `models.lock.json` 進版控。

```powershell
uv run python tools/fetch_models.py           # 下載 + 寫入/驗證 SHA-256
uv run python tools/fetch_models.py --verify  # 只驗證
```

| 檔案 | 來源 | 用途 |
|---|---|---|
| `pose_landmarker_lite.task` | Google MediaPipe | Tier-1（最快、精度最低） |
| `pose_landmarker_full.task` | Google MediaPipe | Tier-1 預設 |
| `pose_landmarker_heavy.task` | Google MediaPipe | 工作站／離線比較 |

想把模型放到別處（例如 `D:\proj\models`）：設定使用者環境變數 `COACH_MODELS_DIR`。
