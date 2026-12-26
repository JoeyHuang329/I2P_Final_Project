# Documentation · 文件索引

## Start here · 先看這些

| Document | Language | For |
|---|---|---|
| [../README.md](../README.md) · [../README.zh-TW.md](../README.zh-TW.md) | EN · 中文 | What it is, how to start · 專案說明與啟動 |
| [../START_HERE.md](../START_HERE.md) | EN | Daily use, page by page · 日常使用 |
| [ARCHITECTURE_TOUR.md](ARCHITECTURE_TOUR.md) | EN | Understand the code in ten minutes · 十分鐘看懂程式 |
| [CHANGE_DRILLS.md](CHANGE_DRILLS.md) | EN | Ten changes with proof commands · 改碼演練 |
| [DEPLOYMENT.md](DEPLOYMENT.md) | EN | Google sign-in and Cloud Run · 登入與部署 |
| [DEMO_CHECKLIST.md](DEMO_CHECKLIST.md) | 中文 | Commands for the day of the demo · Demo 當日終端機清單 |
| [flags.md](flags.md) | 中文 | Every feature switch · 所有功能開關 |
| [v4/問題紀錄_coach.md](v4/問題紀錄_coach.md) | 中文 | Known problems and limits · 問題與限制 |
| [../CHANGELOG.md](../CHANGELOG.md) | EN・中文 | What changed · 更新紀錄 |

## Technical report · 技術報告（2026-12-26，繳交版）

| Document | Language | Content |
|---|---|---|
| [report/01_提案說明書.md](report/01_提案說明書.md) | 中文 | Problems and how each feature solves them · 功能與問題解決 |
| [report/02_方法說明書.md](report/02_方法說明書.md) | 中文 | Exact angles, state machines and thresholds · 判斷角度、狀態機與門檻 |
| [report/03_版本差異_本機_Tunnel_Google.md](report/03_版本差異_本機_Tunnel_Google.md) | 中文 | Laptop, tunnel and Google versions compared · 三個版本的差異 |
| [report/04_技術方法論_十大重點.md](report/04_技術方法論_十大重點.md) | 中文 | Ten core problems: theory, methods, experiments, likely questions · 十個核心問題的理論與方法 |
| [report/05_感知與量測.md](report/05_感知與量測.md) | 中文 | Error sources, filtering, viewing angle, subject lock · 誤差來源、濾波、方向、主角鎖定 |
| [report/06_可靠性_安全與隱私.md](report/06_可靠性_安全與隱私.md) | 中文 | Failure modes, fault injection, threat model, privacy · 故障模式、故障注入、威脅模型、隱私 |
| [report/07_軟體架構與可重現性.md](report/07_軟體架構與可重現性.md) | 中文 | Layers, configuration, extension, mutation testing · 分層、設定、擴充、突變測試 |
| [report/08_問題彙整.md](report/08_問題彙整.md) | 中文 | Problems met, causes and fixes, key ones marked · 遇到的問題、原因與處理，標出關鍵 |
| [report/SPP_Coach_講解.html](report/SPP_Coach_講解.html) | 中文 | All chapters in one page with figures; open it in a browser · 全章節講解網頁，下載後用瀏覽器打開 |
| [report/Technical_Report.docx](report/Technical_Report.docx) | English | Six-page paper in the TANET format · TANET 格式的英文報告 |
| [report/Technical_Report_draft.docx](report/Technical_Report_draft.docx), [report/place_figures.py](report/place_figures.py) | English | The same paper with reserved figure places, and the program that fills them · 預留圖位的草稿與放圖程式 |
| [report/system_architecture.svg](report/system_architecture.svg), [report/feature_architecture.svg](report/feature_architecture.svg) | 中文 | System and feature diagrams · 系統架構圖、功能架構圖 |

## Evidence · 驗證資料

| Document | Content |
|---|---|
| [v4/E09_1226實測結果與修正.md](v4/E09_1226實測結果與修正.md) | Real-camera results of 2026-12-26 · 真人實測結果 |
| [v4/E18_早上測試清單.md](v4/E18_早上測試清單.md) | Test list for the newest features · 新功能測試清單 |
| [mvp/MVP_REPORT.md](mvp/MVP_REPORT.md) | Accuracy targets; most results are still missing · 準確度目標，多數結果尚未填入 |
| [mvp/view_sweep.md](mvp/view_sweep.md), [mvp/k1_sweep.md](mvp/k1_sweep.md) | Synthetic sweeps behind the viewing-angle rules · 視角規則的合成測試 |
| [setup_test_scenarios.md](setup_test_scenarios.md) | How to turn each setup check red · 架機檢查情境 |

## Design · 設計

| Document | Content |
|---|---|
| [v4/](v4/) | E00 is the task overview, E01–E18 one design each · 任務總表與各項設計 |
| [技術報告（上）](技術報告_上_問題定義與感知.md)、[（中）](技術報告_中_動作判斷與處方.md)、[（下）](技術報告_下_語音介面與驗證.md) | Older technical report of 2026-11, replaced by `report/` · 11 月的舊版技術報告，已由 `report/` 取代 |
| [en/conventions.md](en/conventions.md), [en/recording_format.md](en/recording_format.md) | Coordinates, signs, recording format · 座標與錄檔格式 |
| [handoff/](handoff/) | Handover up to V3 · V3 以前的交接文件 |

## History · 歷史紀錄

These describe older versions and may contradict the current program. · 以下說明舊版本，可能和現在的程式不同。

- [legacy/](legacy/) (README up to V3, setup guides, weekly runbooks), [devlog/](devlog/), `runbook_v1_*.md`
- In the project root: `PACKING_REPORT.md`, `PUSH_GUIDE.md`, `SENSOR_UPDATE.md`, `STILLNESS_UPDATE.md`, `WINDOWS_APP.md` (V2 and V3)
