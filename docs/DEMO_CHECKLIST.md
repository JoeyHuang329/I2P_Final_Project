# Demo 當日終端機清單（2026-12-27）

全部在 **PowerShell 7**（輸入 `pwsh`）執行，資料夾是 `D:\Projects\coach`。會用到三個視窗：

| 視窗 | 用途 | 可以關嗎 |
|---|---|---|
| **1 伺服器** | 執行教練程式 | 整場都不能關 |
| **2 Tunnel** | 讓手機連進來 | 整場都不能關 |
| **3 檢查** | 檢查、改碼演練、救急 | 可以 |

**當天三個不要**：不要重建 `.venv`、不要執行 `uv sync` 或更新套件、不要關閉智慧型應用程式控制。

---

## A. 今晚（約 20 分鐘）

### A1. 確認程式版本

```powershell
cd D:\Projects\coach
git switch v4
git pull --ff-only
git status -sb
git diff --stat demo-freeze HEAD -- src config catalog knowledge i18n tools pyproject.toml uv.lock
```

最後一行**沒有任何輸出**，代表產品和凍結版完全相同，只有文件與測試不同。`docs/temp.txt` 顯示未追蹤沒有關係。

CI 變綠後，更新 GitHub 首頁看到的 `main`：

```powershell
git push origin v4:main
```

### A2. 確認模型、語音與資料夾

開一個**新的**視窗再執行。之前測 Google 登入的視窗，可能還指向另一個資料夾。

```powershell
cd D:\Projects\coach
"資料：$env:COACH_DATA_DIR"
"模型：$env:COACH_MODELS_DIR"
Test-Path "$env:COACH_MODELS_DIR\pose_landmarker_full.task", "$env:COACH_MODELS_DIR\pose_landmarker_lite.task"
foreach ($l in "zh_TW","en") { "$l 語音：" + (Get-ChildItem "$env:COACH_DATA_DIR\cache\audio\$l\*.wav").Count }
```

應該看到兩個 `True`，兩種語言各 `120`（多一點沒關係）。

### A3. 完整彩排一次

照 B 到 D 做一遍，包含手機加入。然後用手機**錄下一段成功的操作影片**，存到筆電桌面當備案。

### A4.（可省略）用全新的等級開始

伺服器要先關掉。訓練錄檔不受影響。

```powershell
Rename-Item "$env:COACH_DATA_DIR\players" "players_before_demo"
```

> 建議保留一位已經有紀錄的玩家，才能展示歷史與等級。只想清掉測試用的名字，請在「多人遊戲」頁勾選後移除。

---

## B. 到會場後：開始前 30 分鐘

### B1. 硬體

插電、連上網路、喇叭音量打開。關閉 Teams、Zoom 與「相機」等會使用鏡頭的程式。打開 Windows 的「請勿打擾」。鏡頭放在約 3 公尺外、腰的高度。

### B2. 不要睡眠（視窗 3）

```powershell
powercfg /change standby-timeout-ac 0
powercfg /change monitor-timeout-ac 0
powercfg /change standby-timeout-dc 0
powercfg /change monitor-timeout-dc 0
```

### B3. 確認埠號沒有被占用（視窗 3）

```powershell
Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
  ForEach-Object { Get-Process -Id $_.OwningProcess }
```

**沒有輸出才對。** 如果出現 `python`，那是舊的伺服器，把 `Id` 欄的數字填進去：

```powershell
Stop-Process -Id <Id>
```

### B4. 確認會場網路能用 Tunnel（視窗 3）

```powershell
Test-NetConnection region1.v2.argotunnel.com -Port 7844
```

- `TcpTestSucceeded : True`：可以用。
- `False`：會場擋住了。**改連手機的個人熱點**，再試一次。

---

## C. 啟動：開始前 20 分鐘

順序一定是**先伺服器，後 Tunnel**。

### C1. 視窗 1：伺服器

```powershell
cd D:\Projects\coach
uv run python -m coach.web --profile demo
```

應該看到：

```
[web] http://127.0.0.1:8765/  profile=demo source=camera  (Ctrl+C to quit)
[cam] phone page: run `pwsh tools/tunnel.ps1 -Port 8765`, then scan the QR code on the home page
```

瀏覽器會自動打開。如果 `uv` 因為沒有網路而卡住，改用：

```powershell
uv run --no-sync python -m coach.web --profile demo
```

### C2. 視窗 3：自我檢查

```powershell
(Invoke-RestMethod "http://127.0.0.1:8765/health?probe=1").checks | Format-Table label, level, detail -AutoSize
```

不能有 `error`。站立校準是 `warn` 可以接受。

### C3. 視窗 2：Tunnel

```powershell
cd D:\Projects\coach
pwsh tools/tunnel.ps1
```

看到 `[tunnel] 好了：https://….trycloudflare.com` 才算完成。

### C4. 視窗 3：確認網址，並記下來

```powershell
$u = (Invoke-RestMethod http://127.0.0.1:8765/api/phone).url
$u
curl.exe -s -o NUL -w '%{http_code}' "$u/"
```

最後應該顯示 `403`。這代表 Tunnel 有通，而且外人打不開首頁。**這個視窗留著**，`$u` 在 E2 會用到。

### C5. 手機

1. 重新整理筆電首頁，用手機掃 QR code。
2. 按「開啟鏡頭」並允許。看到骨架後放在一旁，保持螢幕亮著。
3. 做 2 下深蹲，確認有次數、有聲音。

第二位玩家要掃的是**房間畫面**上的 QR code，不是首頁的。

### C6.（加分項目）Google 版

```powershell
$cloud = "https://<您的服務網址>.run.app"
Invoke-RestMethod "$cloud/api/alive"
```

看到 `ok = True` 就是活著。用手機的行動網路打開一次，先把它喚醒。

---

## D. 展示時

| 展示 | 在哪裡做 | 提醒 |
|---|---|---|
| 棒式：撐起來會計時，躺下就停 | 動作卡 → 標準棒式 | 側面 |
| 深蹲：做一下很淺的，看原因 | 動作卡 → 標準深蹲 | 側面 |
| 檢討影片 | 結算頁 → 檢討這一組 | 要用**筆電鏡頭**做的那一組 |
| 聊天排菜單 | 首頁 → 告訴教練你想練什麼 | 「練腿，15 分鐘，膝蓋不舒服」 |
| 兩人對戰 | 多人遊戲 → 同時 | 開合跳要**正面**，兩人都通過檢查才倒數 |

- 只展示標準深蹲、標準棒式、標準伏地挺身、標準與踏步開合跳。
- 今天是週日，首頁的課表按鈕會寫「**仍然現在練**」，這是正常的。
- 架機檢查通過後不要轉身。
- 被問到膝蓋內夾：「側面看不準，所以我們選擇不說。」

### 評審要求改程式時（視窗 3）

```powershell
cd D:\Projects\coach
uv run python tools/drill_proof.py squat        # 改之前：6 下中 3 下有效
notepad config\defaults.yaml                    # 搜尋 squat:，bottom_enter 95→85、bottom_exit 105→95
uv run python tools/drill_proof.py squat        # 改之後：2 下有效
git diff                                        # 給評審看只改了哪兩行
```

要在畫面上看到效果，**伺服器必須重開**（視窗 1 按 `Ctrl+C`，再執行 C1），接著做 E2。

展示完還原：

```powershell
git restore config/defaults.yaml
```

其他題目：[CHANGE_DRILLS.md](CHANGE_DRILLS.md)。

---

## E. 出問題時

### E1. 對照表

| 現象 | 處理 |
|---|---|
| `Errno 10048` | 舊伺服器還在。做 B3，再重開 |
| `WinError 4551` | 用到了別的 `.venv`。確認在 `D:\Projects\coach`，改用 `uv run --no-sync …` |
| `ModelMissingError` | 這個視窗沒有讀到環境變數。關掉，重新開一個新的視窗 |
| 首頁沒有 QR code | Tunnel 沒開，或伺服器重開過。做 E2 |
| 手機顯示 Forbidden | QR code 過期。重新整理筆電頁面，再掃一次 |
| Tunnel 拿不到網址 | 等 1–2 分鐘；不行就換手機熱點，再執行一次 C3 |
| 鏡頭打不開 | 關閉其他使用鏡頭的程式，檢查鏡頭蓋與 `Fn` 鏡頭鍵 |
| 一直過不了架機檢查 | 看是哪一項紅色。真的趕時間才按「管理員：跳過檢查」，這一組不會有經驗值 |
| 沒有聲音 | 檢查 Windows 輸出裝置。用手機鏡頭時，聲音從**手機**出來 |
| 每一下都是半程 | 轉向更側面，讓全身入鏡 |
| 骨架跟到別人 | 請旁人離開畫面。還沒開始計數時，按「重新鎖定我」 |

### E2. 伺服器重開後，讓 Tunnel 繼續使用

視窗 2 還開著時，不用重開 Tunnel。在**視窗 3**（還記得 `$u` 的那一個）執行：

```powershell
Invoke-RestMethod http://127.0.0.1:8765/api/phone -Method Post -ContentType "application/json" -Body (@{ url = $u } | ConvertTo-Json)
```

看到網址就好了。**手機一定要重新掃 QR code**，因為通行碼每次都不同。如果 `$u` 不見了，就在視窗 2 按 `Ctrl+C`，再執行 C3。

### E3. 備案順序

1. **沒有網路**：不開 Tunnel。用筆電鏡頭展示，多人遊戲改用「輪流」。
2. **鏡頭壞了**：動作卡按「用合成人偶試跑」，或播放今晚錄的影片。
3. **伺服器開不起來**：回到凍結版。

   ```powershell
   git stash                          # 有改過檔案時才需要
   git switch --detach demo-freeze
   uv run --no-sync python -m coach.web --profile demo
   ```

   Demo 後回來：`git switch v4`，有 stash 時再執行 `git stash pop`。

4. **筆電壞了**：用手機打開 Google 版。

---

## F. 結束後

1. 視窗 2 按 `Ctrl+C`，再到視窗 1 按 `Ctrl+C`。

2. **關掉 Google 版，不然會一直收費。** 出現提示時輸入 `yes`。

   ```powershell
   pwsh tools/deploy_cloud.ps1 -Project <專案 ID> -Stop
   ```

3. 恢復電源設定（這裡用常見的分鐘數，請依您原本的設定調整）：

   ```powershell
   powercfg /change standby-timeout-ac 30
   powercfg /change monitor-timeout-ac 10
   powercfg /change standby-timeout-dc 15
   powercfg /change monitor-timeout-dc 5
   ```

4. 確認沒有留下修改：

   ```powershell
   git status -sb
   ```

5. **刪除同學或評審的錄影。** 筆電鏡頭會保存影片，請先看今天有哪些：

   ```powershell
   Get-ChildItem "$env:COACH_DATA_DIR\sessions" -Directory | Where-Object Name -like "2026-12-27*"
   ```

---

## 一頁版

```powershell
# 視窗 3：準備
cd D:\Projects\coach
powercfg /change standby-timeout-ac 0; powercfg /change monitor-timeout-ac 0
Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue      # 要沒有輸出

# 視窗 1：伺服器
cd D:\Projects\coach
uv run python -m coach.web --profile demo

# 視窗 2：Tunnel（伺服器好了才開）
cd D:\Projects\coach
pwsh tools/tunnel.ps1

# 視窗 3：檢查
(Invoke-RestMethod "http://127.0.0.1:8765/health?probe=1").checks | Format-Table label, level, detail -AutoSize
$u = (Invoke-RestMethod http://127.0.0.1:8765/api/phone).url; $u
```
