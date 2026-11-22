# Runbook v1 · Day 1 上午（程式碼包 A：套用、驗收、CLI 實機）

> 2026-11-21 ｜ 對應 `04_MVP兩日衝刺計畫.md` §2 的上午 1、上午 2
> 專案資料夾：**`D:\Projects\coach`**（沿用舊資料夾，理由見 `docs/devlog/v1_pack_a.md` §2.1）
> 全部指令在 **PowerShell 7** 執行；不用 conda、不用 WSL

---

## 0. 這一包做了什麼（30 秒版）

- 13 張變化卡（`catalog/*.yaml`）＋處方迴圈：語音指示 → 鏡頭量起始姿勢 → 不對就提醒 → 計數 → 每一下檢查深度、節奏、手距／站距
- 兩個新的安全偵測器：伏地挺身塌腰 `PU_SAG`、深蹲膝內夾 `SQ_VALGUS`
- **深蹲改為兩段式**（E2 的掃描結果）：先**面對鏡頭**站好量站距，聽到（或看到）「請轉成側面」再轉 90° 開始蹲
- **窄距伏地挺身的鏡頭**放在「斜側偏側面」：從正側面往您頭的方向轉約 30°（|φ| 45–65°）
- 側面的伏地挺身卡**不量手距**（側面看不到兩手的距離）

## 1. 套用（約 10 分鐘）

```powershell
Set-Location D:\Projects\coach
git status --short                         # 應該是空的；有東西先 commit 或 git stash
git switch main
git pull --ff-only
git switch v1 2>$null; if ($LASTEXITCODE -ne 0) { git switch -c v1 }   # 沒有 v1 就從 main 開

# 方法 A（建議）：套用 patch，可以先檢查
git apply --check $HOME\Downloads\coach_pack_a.patch    # 沒有輸出 = 可以套
git apply $HOME\Downloads\coach_pack_a.patch

# 方法 B：解壓縮覆蓋（patch 套不上時用）
# Expand-Archive -Path $HOME\Downloads\coach_pack_a.zip -DestinationPath D:\Projects\coach -Force

git status --short                         # 應看到 23 個 M（修改）與 19 個 ??（新增）
```

> 下載位置不同就把 `$HOME\Downloads` 換掉。`pyproject.toml` 與 `uv.lock` 沒有變，不需要 `uv lock`。

## 2. 上午 1：驗收（約 20 分鐘）

| # | 指令 | 通過條件 | 沒過怎麼辦 |
|---|---|---|---|
| 2.1 | `uv sync --locked` | 沒有錯誤 | 貼最後 20 行給我 |
| 2.2 | `uv run python -m pytest -q` | **319 passed、2 skipped**（Windows 約 2–3 分鐘） | 貼 `FAILED` 那幾行與 `-q` 最後 40 行 |
| 2.3 | `uv run python -m ruff check src tests tools` | `All checks passed!` | 同上 |
| 2.4 | `uv run python -m coach --list-variations` | 列出 13 張卡 | — |
| 2.5 | 下方「合成 smoke」 | 每張卡都有 `[prescription] ready ok=True`，次數非 0 | 貼該卡的輸出 |
| 2.6 | 讀 `docs/mvp/view_sweep.md`、`docs/mvp/k1_sweep.md` | 看懂 E2 為什麼是兩段式 | 有疑問直接問 |

```powershell
# 2.5 合成 smoke：每張伏地挺身／深蹲卡在合成資料上跑 16 秒（不開鏡頭、不錄檔）
foreach ($v in "pu_wall","pu_incline","pu_knee","pu_std","pu_narrow","sq_chair","sq_std","sq_wide","sq_split") {
  "=== $v"
  uv run python -m coach --profile synthetic --variation $v --headless --no-record `
    --set source.synthetic.seconds=16 | Select-String "^\[(setup|prescription|rep 1\])"
}
```

驗收過了就 commit：

```powershell
git add -A
git commit -m "pack-a: variation catalog, prescription loop, PU_SAG/SQ_VALGUS, view & K1 sweeps"
git push -u origin v1
```

## 3. 上午 2 之前：三件準備（約 15 分鐘）

### 3.1 模型檔還在嗎

```powershell
uv run python tools/fetch_models.py        # 已經有會直接通過（W1 下載過）
```

### 3.2（建議）把 97 句語音合成起來

不合成也能測：所有提示會變成「嗶」一聲，看終端機就知道系統說了什麼。合成後開場指示與修正提示都有人聲（需要網路，約 3–5 分鐘）：

```powershell
uv sync --locked --group tts
uv run python tools/synth_cues.py --engine edge --lang all --scope all
uv run python tools/synth_cues.py --verify --lang all
uv sync --locked                           # 之後回到不含 tts 的環境（edge-tts 只在建置期用）
```

edge-tts 失敗 → `--engine sapi`（需 Windows 中文語音，見 `docs/setup/07_audio_tts.md`）。

### 3.3 站立校準（每次移動鏡頭後做一次）

沒有校準時，系統對視角的信心會打折，所有旋鈕與偵測器都以 `degraded` 模式運作（安全偵測閾值 × 1.25）。

```powershell
uv run python -m coach --no-record          # 幾何檢視模式
# 面對鏡頭站直、手自然下垂 → 按 c → 站著不動 3 秒 → 終端機出現 [calib] ok -> ...\last_standing.json → 按 q
$calib = Join-Path ($env:COACH_DATA_DIR ?? "D:\Projects\coach\data") "calib\last_standing.json"
Test-Path $calib                           # True
```

之後每一組都加 `--calib $calib`。**鏡頭動過就重做。**

## 4. 上午 2：CLI 實機（約 1.5 小時）

### 4.1 鏡頭擺位

| 卡片 | 擺位 | 鏡頭高度 | 距離 | 備註 |
|---|---|---|---|---|
| `pu_std`、`pu_incline`、`pu_knee` | 正側面（鏡頭在您身體側邊） | 約 0.5 m | 2.0–2.5 m | 頭朝畫面左或右都可以 |
| `pu_wall` | 正側面 | 腰高 | **約 3 m**（站姿，全身要入鏡） | 腳尖離牆約 0.8 m |
| `pu_narrow` | **斜側偏側面**：從正側面再往您頭的方向轉約 30° | 約 0.5 m | 約 2 m | 架機檢核會說「請再側身／轉正一點」，照著調 |
| `sq_std`、`sq_wide`、`sq_chair` | **先正面 → 再正側面**（人轉，鏡頭不動） | 腰高 | 2.5–3 m | 量完站距會說「請轉成側面」 |
| `sq_split` | 正側面 | 腰高 | 2.5–3 m | 每腳一組：做完換腳再開一組 |

### 4.2 這四張必做（04 的上午 2），每張 5 下

```powershell
uv run python -m coach --variation pu_std     --subject s01 --calib $calib
uv run python -m coach --variation pu_incline --subject s01 --calib $calib
uv run python -m coach --variation sq_std     --subject s01 --calib $calib
uv run python -m coach --variation sq_wide    --subject s01 --calib $calib
```

每一組的流程與您應該看到的終端機輸出：

| 階段 | 您做 | 終端機 |
|---|---|---|
| 架機檢核 | 照畫面左上的清單調整位置，直到全部 ✓ 維持 1 秒（站著做即可） | `[setup] passed at t=… view frozen at 88 deg -> PRESCRIBE` |
| 處方確認 | **檢核通過後再**照開場指示擺好起始姿勢（伏地挺身：趴下撐在頂端；深蹲：面對鏡頭站好）。系統會等您就位才開始量 | `[prescription] pu_incline …`；不對時 `[prescription] fix incline -> cue_raise_hands_more` |
| 達標 | 保持 1 秒 | `[knob] setup incline 27.10 expect=[10.0, 32.0] OK (full)`、`[prescription] ready ok=True` |
| （深蹲）轉身 | 原地轉成側面 | `[prescription] stance measured; turn side-on …` → `[setup] counting view frozen at 87 deg` |
| 計數 | 做 5 下 | 每一下 `[rep n] VALID …` 與 `[knob] rep n rom …` |
| 結束 | 按 `q` | JSON 摘要，`prescription.knobs` 有各旋鈕的 `ok / n / undetermined` |

按鍵：`q` 結束、`l` 切換語言、`a` 靜音、`s` 截圖、`p` 效能。結束時會問 RIR，直接按 Enter 跳過即可。

### 4.3（有時間再做）其餘五張與兩個刻意做錯

```powershell
uv run python -m coach --variation pu_knee   --subject s01 --calib $calib
uv run python -m coach --variation pu_narrow --subject s01 --calib $calib
uv run python -m coach --variation pu_wall   --subject s01 --calib $calib
uv run python -m coach --variation sq_chair  --subject s01 --calib $calib
uv run python -m coach --variation sq_split  --subject s01 --calib $calib

# 刻意做錯：窄距卡故意手與肩同寬 → 應該每 3 秒聽到「手再靠近一點」，10 秒後照樣開始
uv run python -m coach --variation pu_narrow --subject s01 --calib $calib --condition "error:K2"
# 「慢慢下」：正常速度做 → 連續 2 下後應聽到「下放慢一點」
uv run python -m coach --variation pu_std --slow --subject s01 --calib $calib --condition "error:K4"
```

膝內夾（`SQ_VALGUS`）在兩段式深蹲的計數階段是側面，依視角合約**不會說話**——這是設計（「看不清楚寧可不說」）。要在真人資料上驗證膝內夾，請另外錄一段正面深蹲：

```powershell
uv run python -m coach --exercise squat --view frontal --subject s01 --calib $calib `
  --condition "error:SQ_VALGUS" --set engine.fsm.squat.signal=knee_angle_3d
```

（正面時 2D 膝角沒有意義，所以計數改用 3D 膝角；這段只拿來驗膝內夾。）

### 4.4 最常見的狀況

| 狀況 | 可能原因 | 先試 |
|---|---|---|
| 處方確認「請先擺好起始姿勢」不消失 | 還沒進入動作姿勢（伏地挺身要趴下、手臂打直撐在頂端） | 趴好後停 1 秒；10 秒逾時從趴好那一刻才開始算（包 A.1） |
| 架機檢核一直不過「視角」 | 擺位不在該卡的範圍 | 看清單上的提示（再側身／轉正）；窄距卡最容易 |
| 架機檢核「太遠／太近」 | 人在畫面中的佔比 | 牆壁卡要退到 3 m；窄距卡靠近到 2 m |
| 處方確認一直說同一句、10 秒後逾時 | 範圍與真人不合，或量測偏差 | **照下方格式回報**，附上 `[knob] setup …` 那一行的數值；這正是上午 2 要找的東西 |
| 深蹲轉身後不開始 | 第二次架機檢核沒過 | 確認轉到正側面、全身入鏡 |
| 計數全是 INVALID | 看 reason：`HALF_REP` 太淺、`BOUNCING` 太快、`PU_SAG` 塌腰 | 回報 |
| 只有「嗶」沒有人聲 | 語音沒合成 | 做 §3.2；不做也不影響測試 |

## 5. 回報格式（一次貼一批）

```
[Day1-上午2] 卡片: pu_incline  鏡頭: 側面 2.3m 高 0.5m  光線: 室內白天  校準: 有
現象: 處方確認一直說「手再撐高一點」，但我已經撐在椅子上（椅高 50 cm）
[knob] setup 那一行: [knob] setup   incline     8.70 expect=[10.0, 32.0] MISS (full)
終端機最後 30 行: <貼上>
錄檔: <資料夾名稱，在 data\sessions\ 底下>
```

**每張卡都請回報一行，即使一切正常**（例：「pu_std：OK，incline −1.2，5/5」）——正常的數值同樣是校正範圍的依據。

## 6. 退回

```powershell
git switch main                           # 回到 W3（v1 分支保留）
# 或只丟掉還沒 commit 的套用：
git restore . ; git clean -fd catalog docs/mvp src/coach/catalog.py src/coach/engine/prescription.py
```
