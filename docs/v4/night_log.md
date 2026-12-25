# 夜間紀錄（2026-12-26）

> 規則見 E16。狀態表由 N0 建立。

## 狀態

| 任務 | 狀態 | commit | tag | 全套測試 | 備註 |
|---|---|---|---|---|---|
| N0 基礎 | done | 11f4ed4 | night-N0 | 954 | CI 字型問題、偶發失敗都已修好 |
| N1 超標＋標準值 | done | cb4195a | night-N1 | 991 | 合成語音要補：2 句 |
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

### N0 基礎

- 新開關 11 個，全部預設關；`goal_chat`、`highlights` 改成 `false`（使用者 12/26 決定）。`--profile preview` 全開。
- **預設行為不變的測試**：`tests/test_defaults_unchanged.py`。基準 `tests/data/defaults_v4_night_base.json` 在還沒改任何 `src/` 時錄下：每一頁的按鈕與連結（中英）、事件的種類與欄位、結算摘要、產生的檔案、課表檔案的欄位；另外檢查新路由在預設設定下一律 404。
- **CI（ubuntu）失敗已修**：`text.py` 不再改整個程式的語言，只有疊圖函式（`@drawn`）在沒有中文字型時用英文。`test_explain_card` 那一題原本要求畫面上一定是中文，改成「有字型畫中文、沒有字型畫英文」兩種都驗，不是放寬。
- **`test_plan_runner` 的偶發失敗已修**。重現：20 個行程同時跑，60 次有 42 次不正常。原因是**測試**的競爭：檢查完「還在進行」之後，課表剛好做完，測試接著按「開始」，合法地開了新的一場（提示變成 8 次）。改成在最後一組結束前設一道門，等測試不再按按鈕才放行。同樣負載 60 次 0 失敗。
- 另一個現象：同時跑很多份時有行程卡住。`TestClient` 沒有用 `with` 時每個請求都新建一對本機 socket，會把本機連接埠用光；只影響測試，這一題已改成共用。

### N1 超標＋標準值

- `SetController` 加上 `waiting → overtime → done`；沒有規則（開關關閉）時與 A2 逐字相同，A2 的測試沒有改。
- 標準值規則在 `engine/standards.py`（純函式），存檔在 `coach/progress.py`。§3.2 的四列例子都有測試。
- **決定**：
  - 同一場裡每一組都和「開始這一場時的標準」比，所以做很多組不會越調越高（等於 §3.3 的「同一場之中不改」）。
  - 停在一下的中間超過 12 秒（`overtime.stuck_s`）也算結束，否則坐在地上休息會一直不結束。
  - 「連續兩個訓練日」以每天最好的一組判斷；當天後來做到七成就把下調還原；一下都沒嘗試的組不算。
  - 還沒有標準值時，先用本週計畫裡這張卡的劑量，沒有才用初學者劑量。
  - 棒式的「最後連續無效」換成「最後那一次姿勢跑掉的時間」不算進品質。
- **沒把握**：真人做完要休息時，會不會剛好被算成新的一下而延後結束；合成來源測不出來，要真人試。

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
