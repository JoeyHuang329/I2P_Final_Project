# C · 修正包說明

## `0001-fix-PL_SAG-honour-the-card-s-signal-override-pl_knee.patch`

| 項目 | 內容 |
|---|---|
| 基準 | `V3` 分支 `66f2350` |
| 改動 | `src/coach/engine/detectors/pl_sag.py`：`signal="body_line_deg"` → `signal=cfg.signal or "body_line_deg"`（與 PU_SAG、SQ_VALGUS 一致）；`tests/test_detectors.py` 新增 `test_pl_sag_uses_card_signal_override` |
| 為什麼 | `pl_knee` 卡指定 PL_SAG 用 `body_line_knee_deg`（肩–髖–膝），但偵測器忽略覆寫、一律用肩–髖–踝；跪姿時踝不在身體線上 → 漏報或誤報（A7 R1） |
| 驗證 | 未修正時新測試失敗（1 failed）；修正後全套 **616 passed, 2 skipped**；ruff 通過（Linux、Python 3.11） |
| 影響範圍 | 只有 `pl_knee`（唯一有 PL_SAG 覆寫的卡）；其他棒式卡行為不變 |

### 套用（PowerShell）

```powershell
cd D:\Projects\coach                       # 您的專案資料夾
git switch V3
git status                                  # 要乾淨
git am "$HOME\Downloads\0001-fix-PL_SAG-honour-the-card-s-signal-override-pl_knee.patch"
uv run python -m pytest tests/test_detectors.py
uv run python -m pytest -m "not camera and not model"
git push origin V3                          # PR #2 會自動更新
```

`git am` 失敗：`git am --abort` → `git apply --3way <patch>` → `git commit -am "fix(PL_SAG): honour card signal override"`。

實機確認（選做）：選 `pl_knee`，做跪姿棒式，刻意讓髖往下掉，應聽到「臀部抬起來，核心收緊」；正常姿勢不應響。
