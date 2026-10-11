# devlog

- 每篇用 `TEMPLATE.md`；工具自動產生的證據放在子資料夾：
  - `w0_smoke/`：`tools/smoke_test.py`、`tools/audio_latency.py` 的 JSON
  - `w0_knee/`：`tools/knee_curve.py` 的 png/json/csv
  - `w1_view_check/`：`tools/view_check.py` 的表格
  - `env/`：`tools/env_report.py` 的環境指紋、`diagnose_windows.ps1` 與 `tools/camera_probe.py` 的輸出
  - `w2_fit/`：`tools/fit_fsm.py` 的擬合結果（json / yaml / png）
- 圖片請 < 500 KB；原始影片**不放這裡**（放 `COACH_DATA_DIR`）。
