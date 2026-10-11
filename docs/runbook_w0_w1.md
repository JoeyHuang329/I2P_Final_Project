# Runbook：第 0–1 週（照著做就會過驗收）

> 對應 `執行計畫_上部_第二版` 的 W0、W1，並套用您的三個限制：**uv 取代 conda、PowerShell 取代 WSL、Docker 不使用**。
> 每個任務列出：要跑的指令 → 期望看到什麼 → 存什麼進 devlog。
> 新增兩項任務 **T0.7** 與 **T1.8**（理由見 §3）。

---

## 0. 時間帳

| 週 | 原計畫 | 本版 | 差異 |
|---|---|---|---|
| W0 | 15.0 h | **15.5 h** | −0.5 h（T0.1 不做 WSL 對照，改做 host API 對照，時間相同）、+1.0 h（T0.7） |
| W1 | 19.0 h | **19.0 h** | T1.1–T1.6 的程式已寫好，您的工作從「寫」變成「讀懂 + 實機驗收 + 調參」，省下約 6 h；+1.5 h（T1.8 驗收與理解） |

**W1 省下的時間請不要拿去做 W2**——計畫書說 W1 是地基，請把它投在 §2 的「讀懂」上。您之後九週都會在這上面蓋東西。

---

## 1. 第 0 週

### T0.1 Windows 原生最小迴圈（2 h）

```powershell
uv run python tools/smoke_test.py --list-audio       # 看有哪些 host API（MME / DirectSound / WASAPI）
uv run python tools/camera_probe.py                   # ★ W1 修正：先看哪個 index × API 讀得到畫面
uv run python tools/smoke_test.py                     # 自動（MSMF → DSHOW）；空白鍵嗶聲、p 統計、Esc 結束
uv run python tools/smoke_test.py --api dshow         # 對照組（您的內建 MIPI 鏡頭 DSHOW 打不開，屬預期；USB webcam 才比得了）
uv run python tools/smoke_test.py --minutes 5         # 耐久：5 分鐘
uv run python tools/audio_latency.py                  # 喇叭→麥克風迴路，各 host API 往返延遲
```

| 通過標準 | 看哪裡 |
|---|---|
| read 平均 < 35 ms、p95 < 50 ms | 結束時印出的 JSON `read_ms` |
| 實際 FPS ≥ 0.93 × 協商 FPS | `fps_actual` vs `negotiated.fps`；`pass: true` |
| 5 分鐘 `late_frames_gt_1p5x_period` 很少（< 1%） | JSON |
| WASAPI 往返延遲 p50 明顯低於 MME | `audio_latency_*.json` |

**存證**：`docs/devlog/w0_smoke/*.json`（自動產生）+ 一張截圖（按 `s`）→ commit。

> 取代原「WSL 對照」：您不用 WSL，所以改成 **DSHOW vs MSMF**（攝影機）與 **MME vs DirectSound vs WASAPI**（音訊）兩組對照。
> 報告裡的論述從「為什麼不用 WSL」改成「為什麼選 MSMF/DSHOW 自動 + WASAPI」，證據力相同，而且更貼近實際架構決策。
> ★ W1 實測：您的內建鏡頭 DSHOW 打不開（MIPI 鏡頭只走 MSMF）——這本身就是一個值得寫進報告的發現，見 `setup/06_windows_troubleshooting.md` §2。
> 待查證清單 §4.1 的狀態請改成「改以 host API 對照驗證」。

**若失敗**：先看 [`setup/06_windows_troubleshooting.md`](setup/06_windows_troubleshooting.md)；再試 `--api msmf`、`--index 1`、`--fourcc ""`（不強制 MJPG）、確認相機隱私權限與沒有其他程式占用。
音訊：`--audio-device <WASAPI 裝置編號>`、`--blocksize 128`。

### T0.2 環境（2 h）

照 [`setup/00_overview.md`](setup/00_overview.md)。完成條件：

```powershell
uv sync --locked ; uv run python -m pytest            # 全部 passed（W2 版約 190 個；camera/model 標記者可能 skipped）
uv run python -m coach --print-config                 # 印出 JSON，layers = defaults + laptop_demo
git log --oneline | Select-Object -First 1  # 第一個 commit 已 push
```

### T0.3 MediaPipe + Profiler（2 h）

```powershell
uv run python tools/fetch_models.py                     # 下載 lite/full/heavy，寫 models.lock.json
uv run python -m coach                                            # 按 p 看 infer 的 mean/p95
uv run python -m coach --set perception.tier1.model=lite          # 比較
uv run python -m coach --set perception.tier1.model=heavy
```

把三個 model 的 `infer` mean/p95 與主觀穩定度（深蹲底部膝點會不會跳）寫進 devlog。
**注意**：MediaPipe 1.x 已經沒有 `mp.solutions`，計畫書中「當天就能跑」的前提變成「先下載 .task 模型」。

### T0.4 親眼看訊號（1.5 h，不能跳過）

```powershell
uv run python tools/record_clip.py --seconds 30 --name w0_squat_side     # 側面、鏡頭約髖高、2.5–3 m
uv run python tools/knee_curve.py $env:COACH_DATA_DIR\clips\w0_squat_side.mp4
```

產出 `docs/devlog/w0_knee/w0_squat_side.{png,json,csv}`。JSON 的三個欄位就是驗收要您「講得出來」的三件事：

1. `standing_deg_p90`：站直時的膝角（真的有 170° 嗎？多數人 172–178°）
2. `bottoms_deg` / `bottom_spread_deg`：每一下底部與分散度
3. `jitter_rms_raw_deg` vs `jitter_rms_filtered_deg`：濾波前後的抖動

`suggested_start` 只是 W2 T2.4 擬合的**起點**，不是答案。
沒有影片時先跑 `uv run python tools/knee_curve.py --synthetic` 看「理想曲線」長怎樣，再跟真實的比。

### T0.5 Colab 煙霧測試（1.5 h）

照 [`setup/05_colab.md`](setup/05_colab.md)。存 `docs/devlog/w0_colab_result.json`。

### T0.6 CV 補課（6 h）

照 [`study/cv_primer.md`](study/cv_primer.md)：四個主題，每個主題都對到本 repo 的一段程式與一個測試，
最後有 8 題自我檢核。

### T0.7 （新增）可重現性地基（1 h）

| 子項 | 指令 | 完成條件 |
|---|---|---|
| 模型鎖定 | `uv run python tools/fetch_models.py` | `models/models.lock.json` 有 3 筆 SHA-256，已 commit |
| 環境指紋 | `uv run python tools/env_report.py` | `docs/devlog/env/<主機>_<日期>.md`，已 commit |
| CI | push 後看 GitHub Actions | windows + ubuntu 兩個 job 皆綠 |
| 第二台機器 | 在 GPU 工作站 `git clone` → `uv sync --locked` → `fetch_models.py --verify` | 兩份 env_report 的套件與模型雜湊一致 |

### W0 驗收清單

- [ ] smoke_test `pass: true`（DSHOW 或 MSMF 至少一個），5 分鐘耐久通過
- [ ] host API 對照 JSON 已 commit（取代 WSL 截圖）
- [ ] repo 已 push、CI 綠
- [ ] Profiler 印得出 infer 的 mean/p95（lite/full/heavy 各一）
- [ ] `w0_knee_angle.png`（= `docs/devlog/w0_knee/*.png`）存檔，能講出三個特徵
- [ ] Colab：GPU 型號、50 MB 上傳秒數、Drive 讀寫速度已記錄
- [ ] models.lock.json、env_report 已 commit
- [ ] devlog 第一篇（模板：`docs/devlog/TEMPLATE.md`）

---

## 2. 第 1 週

> W1 的程式碼已經在 repo 裡。您這週的工作是：**逐檔讀懂 → 實機驗收 → 調參 → 記錄**。
> 建議閱讀順序就是資料流的順序：
> `source/base.py → perception/types.py → perception/skeletons.py → core/registry.py → plugins.py → core/config.py
> → perception/tier1/mediapipe_backend.py → filtering/one_euro.py → geometry/* → app/pipeline.py → app/live.py`

### T1.1 核心地基（讀懂 + 改一次）

讀 `core/registry.py`、`perception/types.py`、`perception/skeletons.py`、`core/profiler.py`。
**練習**（10 分鐘，驗證您真的懂 Registry）：在 `source/` 新增一個假的 `NoiseSource`（只吐雜訊影像），
註冊為 `noise`，在 `plugins.py` 加一行，然後 `uv run python -m coach --set source.kind=noise` ——
您會發現 config 的 `Literal` 擋下它。這就是「Registry 決定能不能建、pydantic 決定能不能設」的分工；
要開放它，`SourceCfg.kind` 也要加上 `"noise"`。做完 `git restore` 丟掉即可。

### T1.2 Config + Camera + MediaPipe

```powershell
uv run python -m coach --print-config
uv run python -m coach --profile gpu_full --print-config | Select-String model     # heavy
uv run python -m coach --set perception.tier1.devcie=cuda                         # ★ 應立即報錯
uv run python -m coach --list
```

### T1.3 One Euro 雙支線 + 調參（3 h，本週最需要您動手的一項）

預設 `beta = 4.0`（**單位：軀幹長/秒**）。這個值來自合成深蹲的掃描：

| beta | 深蹲延遲 | 靜止抖動（膝角 RMS） |
|---|---|---|
| 0.7（計畫書） | ~100 ms | 0.38° |
| 2 | ~67 ms | 0.52° |
| 4（目前預設） | ~33 ms | 0.66° |
| 8 | ~33 ms | 0.83° |

合成雜訊不等於 MediaPipe 雜訊，所以請用 T0.4 的真實錄影重掃：

```powershell
foreach ($b in 0 1 2 4 8) {
  uv run python tools/knee_curve.py $env:COACH_DATA_DIR\clips\w0_squat_side.mp4 `
     --out-dir docs\devlog\w1_beta_$b --set filtering.one_euro.beta=$b
}
```

調參順序（04 §7.1）：**先 `beta=0` 調 `mincutoff` 到靜止不抖，再加 `beta` 到快速不拖**。
在即時視窗按 `r` 疊上未濾波骨架（紅細線），按 `s` 截圖 → 這張就是 W9 消融 1 的圖。

### T1.4 人體座標系 + 尺度

```powershell
uv run python -m coach --log-csv $env:COACH_DATA_DIR\traces\turn.csv     # 站在鏡頭前，10–15 秒慢慢原地轉一圈
uv run python tools/plot_trace.py $env:COACH_DATA_DIR\traces\turn.csv
```

**驗收**：`total rotation ≈ ±360°`、`jumps > 30° = 0`。
背對相機那段 MediaPipe 常把左右對調而出現跳變——若跳變**只**出現在 |φ| > 150° 的區間，記進 devlog，
那是模型限制不是座標系錯誤。先跑一次合成版確認工具本身正常：
`uv run python -m coach --profile synthetic --headless --set source.synthetic.motion=turn source.synthetic.yaw_deg=0 source.synthetic.seconds=12 --log-csv data\traces\turn_syn.csv`

**為什麼不照計畫書的軸**：見 [`conventions.md`](conventions.md) §2——計畫書的 z 軸方向剛好反了，而轉圈測試**看不出來**（曲線一樣平滑，只是差 180°）。`tests/test_geometry.py::test_forward_axis_points_at_camera_when_facing_it` 守著這件事。

### T1.5 重力 + 翻滾角

在即時視窗正面站好按 `c`（3 秒，手自然下垂）。HUD 會顯示 `calib: ok` 與 `roll`。
校準結果存到 `$env:COACH_DATA_DIR\calib\last_standing.json`；下次可 `uv run python -m coach --calib <path>` 直接載入。

| 測試 | 期望 |
|---|---|
| 正常架設 | `roll` 在 ±3° 內 |
| 把相機刻意歪 10° 再校準 | `roll ≈ ±10°`，骨架角度不受影響 |
| 側面站著按 c | `calib: failed:not_facing_camera`（參考肩寬比必須正面取） |
| 相機歪 > 15° | `failed:not_upright` |

### T1.6 視角估計（含待查證清單 §3.3）

```powershell
uv run python tools/view_check.py                        # 0,15,...,90；先按 c 校準，再逐點按空白鍵
uv run python tools/view_check.py --profile synthetic --angles 0 45 90   # 先用合成跑一次熟悉流程
```

輸出 `docs/devlog/w1_view_check/<時間>.md`：每個角度的 φ 中位數、IQR、A/B 法分量、誤差。
**驗收：max |error| ≤ 10°**。地上膠帶怎麼貼，見 `tools/view_check.py` 開頭說明。

### T1.7 契約測試

`uv run python -m pytest tests/test_contracts.py -v`。兩個紀律測試（禁止數字索引、禁止硬編碼中文字串）
相對附錄 B 做了強化：中文字串檢查改用 AST，不會誤判多行 docstring，也抓得到跨行字串。

### T1.8 （新增）合成真值測試台 + 座標約定（1.5 h）

| 子項 | 做什麼 |
|---|---|
| 讀 | `src/coach/sim/rig.py`、`docs/conventions.md` |
| 跑 | `uv run python -m pytest tests/test_geometry.py tests/test_view.py tests/test_pipeline.py -v` |
| 改一次 | 把 `rig.py` 的 `hfov_deg` 改成 90（廣角手機）跑一次 `test_view.py`——看誤差怎麼變，記進 devlog（這是「相機規格影響視角估計」的第一筆證據） |
| 實機對照 | 舉左手 → 畫面藍色 + L（鏡像開/關各一次） |

### W1 驗收清單

- [ ] 骨架疊圖穩定，`p` 顯示 infer < 25 ms（full 模型）
- [ ] 原地轉圈：`plot_trace.py` 總角度 ≈ 360°、跳變 0（或只在背對區間）
- [ ] `view_check.py`：0–90° 誤差 ≤ 10°（表格已 commit）
- [ ] 濾波前後疊圖存檔（按 r + s）、beta 掃描結果已記錄並決定最終值
- [ ] 舉左手 = 藍色 L
- [ ] `uv run python -m pytest` 全綠、CI 全綠
- [ ] `uv run python -m coach --print-config` 跑得出東西
- [ ] `git tag w1-done`

---

## 3. 兩項新增任務的理由

### T0.7 可重現性地基（模型鎖定 + 環境指紋 + CI）

計畫書把 `laptop_demo` 每週驗證列為硬約束、把「只能在工作站跑的 Demo」列為高機率高衝擊風險，
但沒有任何機制能**證明**兩台機器跑的是同一套東西。三個具體缺口：

1. **MediaPipe 1.x 需要外部模型檔，而官方網址指向 `latest`**。Google 一更新，您在工作站跑的消融和筆電 Demo 就可能用了不同的模型——而且不會有任何錯誤訊息。`models.lock.json` 讓這件事變成「下載時就失敗」。
2. 報告的「實驗環境」章節需要精確版本；`env_report.py` 一鍵產生，且每週 diff 一次就是 `laptop_demo` 檢查點的文字證據。
3. CI 在 Windows 上跑 `uv sync --locked` + 測試：把「能不能在乾淨的 Windows 裝起來」這件事從 W10 前一晚的驚喜，變成每次 push 的例行檢查。

### T1.8 合成真值測試台 + 座標約定

計畫書 W1 的驗收全部是「站在鏡頭前目測」：轉一圈看曲線平不平、站三個點看讀數。目測有兩個問題：
**無法進 CI**（之後任何重構都可能悄悄改壞幾何），而且**抓不到系統性錯誤**。這個測試台在寫 W1 程式時就實際抓到了四個：

| 抓到的問題 | 若沒抓到會怎樣 |
|---|---|
| 計畫書 T1.4 的面向軸方向反了（`cross(右,上)` 是後方） | 轉圈測試照樣平滑；φ 全部差 180°，W2 的視角合約全錯 |
| 正規化座標直接算角度（16:9 下 45° → 61°） | 所有 2D 角度系統性偏差，閾值永遠調不準 |
| 側面視角時用兩肩歐氏距離估肩寬（透視讓遠側肩下沉） | 90° 被估成約 80°，側面合約的邊界判錯 |
| 深蹲前傾 + 相機翻滾讓 3D 面向角偏約 3° | 改成「投影到重力水平面」後消失 |

此外它讓 W5 之前（還沒有 ReplayBackend）就能在沒有攝影機的機器上跑完整條管線，
也是之後 FSM（W2）與偵測器（W4）單元測試的資料來源：`rig.render(RigParams(squat=...))` 可以直接產生「半程」「深蹲到底」等已知真值的序列。
