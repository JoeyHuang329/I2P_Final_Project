# 人體肌群圖多邊形（v1 程式碼包 B）

`front.json`、`back.json` 是本專案自行繪製的簡化人體（200 × 420 座標，原點左上），**不是**從任何
第三方 SVG 轉換而來，因此沒有外部授權問題（與 03 §5.3 原計畫「MIT 授權的開源 SVG」不同，見裁決 H3）。

* `silhouette`：身體輪廓（灰底）
* `regions`：肌群區塊；名稱對應 `knowledge/muscles.yaml` 的 `regions`
* 每個多邊形只寫畫面左半邊，`mirror: true` 的會自動鏡射到右半邊（x → 200 − x）

修改：直接改 JSON 後 `uv run python -m coach.build musclemap`，打開 `src/coach/web/static/generated/muscles/` 檢查。
`uv run python -m coach.build musclemap --debug` 會輸出每個區塊都上色的對照圖 `_debug_front.png` / `_debug_back.png`。
