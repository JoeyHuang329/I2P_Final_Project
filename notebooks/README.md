# notebooks/（Colab 研究工具，不屬於產品）

| notebook | 週 | 用途 |
|---|---|---|
| `00_smoke.ipynb` | W0（T0.5） | GPU 型號、Drive 讀寫、50 MB 上傳驗證 |
| `01_colab_env_check.ipynb` | W1 修正 / W2 | clone 私有 repo、`uv sync --locked`、測試、env_report、跨機器重播一致性 |
| `02_synth_cues_colab.ipynb` | W3 | 用 Kokoro（需要 PyTorch）合成反射軌語音，打包下載到筆電 |
| `10_offline_mesh.ipynb` | W8 | Tier-3 離線網格（附錄 C §5），尚未建立 |

在 Colab：File → Open notebook → GitHub 分頁 → 選本 repo（私有 repo 需授權），或直接上傳 .ipynb。

私有 repo 的 token 一律放 Colab **Secrets**（`GH_TOKEN`），不要寫在 cell 裡。說明見 `docs/setup/05_colab.md`。
