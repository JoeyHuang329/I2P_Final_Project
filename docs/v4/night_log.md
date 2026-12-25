# 夜間紀錄（2026-12-26）

> 規則見 E16。狀態表由 N0 建立。

## 狀態

| 任務 | 狀態 | commit | tag | 全套測試 | 備註 |
|---|---|---|---|---|---|
| N0 基礎 | 未開始 | | | | |
| N1 超標＋標準值 | 未開始 | | | | |
| N2 XP 與等級 | 未開始 | | | | |
| N3 檢討影片 | 未開始 | | | | |
| N4 QR 與 tunnel.ps1 | 未開始 | | | | |
| N5 玩家、多引擎 | 未開始 | | | | |
| N6 輪流模式 | 未開始 | | | | |
| N7 對戰＋手機出聲 | 未開始 | | | | |
| N8 聊天排菜單 | 未開始 | | | | |
| N9 架構導覽＋改碼演練 | 未開始 | | | | |
| N10 Google 登入 | 未開始 | | | | |
| N11 雲端模式 | 未開始 | | | | |
| N12 整場摘要＋雙語 | 未開始 | | | | |
| N13 收尾 | 未開始 | | | | |

## 各項紀錄

<!-- 新的加在這行上面 -->

## 開始前的線索（給 N0）

### GitHub CI：ubuntu-latest 失敗，windows-latest 通過

最近三次失敗（`gh run view <編號> --log-failed`）：

| run | commit | 失敗的測試 |
|---|---|---|
| 51767987641 | `fix(burpee)` | `test_explain_card.py::test_overlay_red_joints_text_not_mirrored_and_no_image_needed`、`test_explain_card.py::test_events_carry_the_card[zh_TW]` |
| 51842121964 | `2c70425`（cp9） | 同上 2 個 |
| 51848504512 | `1ff3caf`（cp15） | 同上 2 個，加上 `test_battle.py::test_battle_during_model_download`、`test_trailing.py::test_stop_button_marks_it_in_the_page_but_not_in_the_log[None]` |

- **不是偶發**：三次都失敗，而且都是應該出現中文的地方變成英文。
- **原因**：`src/coach/app/text.py` 找不到中文字型時呼叫 `i18n.set_lang("en")`，會改掉整個程式的語言。GitHub 的 Ubuntu 沒有中文字型；另一台 Linux 全過，推測是有裝字型。
- **本機重現**：在 Windows 上讓 `coach.app.text.font_path` 固定回傳 `None`，跑這三個測試檔，失敗的正是上表同樣 4 個（12/26 睡前 確認）。
- 和 `test_plan_runner` 的偶發失敗沒有看到關聯，那一個要另外找。
