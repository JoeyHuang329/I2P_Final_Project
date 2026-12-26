# V-rec 錄製清單（9 張卡 × 照做＋做錯 = 18 段，約 40 分鐘）

> 目的：給 `tools/validate_cards.py` 真人資料。門檻要等這份資料出來才調（V2）。
> 錄檔在 `COACH_DATA_DIR\sessions`，不進 Git；進 Git 的只有真值 `docs/mvp/ground_truth.csv` 和報告。

> **12/26 進度**：`jj_std`、`jj_step` 已錄完並通過；`jj_cross` 白天補錄；抬腿 3 張已錄，先用 `tools/review_clip.py` 看原因，**不用重錄**；波比跳白天再錄。詳見 `docs/v4/E09`。

## 開始前

- 光線充足，畫面裡只有一個人，全身（含手腳）都在畫面內。
- 不舒服就跳過那一段，工具會顯示「還沒有」。波比跳放最後，段與段之間休息。
- 每段做**剛好 5 下**。多做或少做沒關係，照實際下數填就好。

## 錄一段（筆電鏡頭）

在同一個 PowerShell 7 視窗先貼一次：

```powershell
function rec($card, $cond) { uv run python -m coach --variation $card --subject s01 --condition $cond --max-frames 2700 --set recording.ask_rir=false }
```

然後一段一行，例如 `rec lr_double normal`。大約 90 秒後自動結束，不必走回電腦；要提早結束就按 `q`。
**開始後先看視窗有沒有畫面**。沒有畫面就按 `q` 重來，那一段會是 0 幀。

用手機當鏡頭時改從網頁錄（`uv run python -m coach.web --set features.phone_camera=true`）。網頁不能填條件，做錯的那幾段在填真值時一定要加 `--condition`。

## 清單（照這個順序，鏡頭只要換 4 次位置）

| ✓ | 卡 | 鏡頭 | 照做：5 下標準動作 | 做錯：5 下 |
|---|---|---|---|---|
| ☐ ☐ | `lr_double` 雙腿抬腿 | 正側面，2.2 m，低 | `rec lr_double normal` | 只抬到約 45°：`rec lr_double half` |
| ☐ ☐ | `lr_bent` 屈膝抬腿 | 同上 | `rec lr_bent normal` | 膝蓋伸直抬：`rec lr_bent wrong` |
| ☐ ☐ | `lr_single` 單腿抬腿 | 側面再往頭的方向轉約 30°，2.0 m，低 | `rec lr_single normal` | 兩腳一起抬：`rec lr_single wrong` |
| ☐ ☐ | `jj_step` 踏步開合 | 正前方，3.9 m，腰高 | `rec jj_step normal` | 做成標準開合跳：`rec jj_step wrong` |
| ☐ ☐ | `jj_std` 開合跳 | 同上 | `rec jj_std normal` | 只動手，腳不動：`rec jj_std wrong` |
| ☐ ☐ | `jj_cross` 交叉開合跳 | 同上 | `rec jj_cross normal` | 手腳都不交叉：`rec jj_cross wrong` |
| ☐ ☐ | `bu_no_jump` 免跳躍波比 | 正側面，3.8 m，腰高 | `rec bu_no_jump normal` | 不做棒式，蹲下手撐地就直接站起來：`rec bu_no_jump wrong` |
| ☐ ☐ | `bu_std` 標準波比跳 | 同上 | `rec bu_std normal` | 最後不跳：`rec bu_std wrong` |
| ☐ ☐ | `bu_pushup` 伏地挺身波比跳 | 同上 | `rec bu_pushup normal` | 跳過伏地挺身：`rec bu_pushup wrong` |

「低」= 約 0.5 公尺。`bu_std` 做錯（不跳）時只會顯示 4 次嘗試，因為每一下要等下一次蹲下才結案；真值仍填 5。波比跳時腳踝和肩膀要留在畫面內，頭出鏡沒關係。

## 每換一次鏡頭位置就檢查

```powershell
uv run python tools/validate_cards.py --status
```

- 有 `[沒錄到]` = 0 幀，要重錄那一段。
- 沒填真值的錄檔會印出現成的指令，把數字改成**您實際做的**再執行：
  - 照做：`--attempted 5 --valid 5`
  - 做錯：`--attempted 5 --valid 0 --condition wrong`（`lr_double` 用 `half`）
- 試錄的、錄壞的不用填真值，不會影響結果。

## 錄完

```powershell
uv run python tools/validate_cards.py --sweep
```

結果在 `docs/validation/new_cards.md`。`--sweep` 只對沒通過的卡列出建議門檻，**不會改任何設定**。
只錄了一部分也可以先跑。時間不夠時，先錄 Demo 會用到的卡。
