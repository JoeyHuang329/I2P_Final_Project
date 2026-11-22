# v1 程式碼包 A：實作歷程（Day 1 上午 1）

> 2026-11-21 ｜ 分支 `v1`（以 `main` 的 `6e7bf30`「W3 - README modifications」為基礎）
> 範圍：04 §2 的「程式碼包 A：引擎」＋ 上午 2 CLI 實機所需的最小串接
> 測試：W3 的 266 個 → **319 passed、2 skipped**（Linux，約 95 秒）；ruff 全過

---

## 1. 範圍界定

| 在這包 | 不在這包（之後的包） |
|---|---|
| 新特徵（3D／2D 寬度比、3D 角度、跪地、分腿蹲、肩–髖–膝身體線） | 網頁介面、`EngineService`、`/health`（包 B） |
| 合成 rig：身高、椅子／墊高／跪姿／牆、手距、站距、膝內夾、分腿蹲、轉身時程 | 肌群圖、示範人偶、知識包載入（包 B） |
| `catalog.py`＋13 張卡的 YAML、載入時交叉檢查 | 評測工具 `eval_*.py`、`mvp_report.py`（包 C） |
| `engine/prescription.py`（處方迴圈）＋ `SetSession` 串接（含兩段式深蹲） | 棒式 4 張卡的合成人偶變化（跪姿、側棒式、長槓桿） |
| `PU_SAG`、`SQ_VALGUS` 偵測器 | 最終 3 張卡（W8） |
| 視角掃描、K1 幾何掃描兩份報告（`docs/mvp/`） | |
| CLI：`--variation`、`--slow`、`--list-variations`；疊圖的處方確認面板 | |
| 3 句新的認知軌 cue；語音庫可載入已合成的認知軌 | 96＋1 句的實際合成（您在上午 2 或下午 1 跑） |

## 2. 時間線與發現

### 2.1 F1：沿用 `D:\Projects\coach`

看過 `project_paths.md` 與 repo 後判斷**不需要新資料夾**：模組分層清楚、266 個測試全過、CI 已在 Windows＋Linux 跑。根目錄有幾個小工具（`find_symbol.py`、`generate_tree*.py`、`project_paths.*`）與三版 `NEEDS_FROM_YOU*.md`，W9 整理 `ARCHITECTURE_TOUR` 時再搬進 `tools/dev/`、`docs/archive/` 即可，不影響開發。**P1 文件裡的 `spp_coach` 路徑一律改讀成 `coach`。**

### 2.2 K1 幾何：先做 rig，再算數字

`support_incline_deg`（腳尖→手腕連線的仰角）W3 就有，定義與 P1 §6 一致，不用改。為了掃描身高 × 椅高，rig 加了「有支撐物的伏地挺身」模板：肩的位置 = 以支點為圓心（半徑 = 支點→肩）與以手腕為圓心（半徑 = 手臂伸展長）兩圓的交點。W3 的參數組合仍走舊的程式路徑，黃金錄檔與舊測試的數字完全不變（`test_legacy_rig_unchanged`）。

結果（`docs/mvp/k1_sweep.md`）：

| 卡片 | 您的條件（171 cm） | 範圍 | 定案 |
|---|---|---|---|
| `pu_incline`，椅高 0.50 m | 27.7° | 10–32° | F5 的 10–30° 上限太貼：155 cm 的人會到 31.6°，放寬到 32° |
| `pu_wall`，腳離牆 0.8 m | 61.4° | 45–80° | 照 F5 |
| `pu_knee` | −0.4° | −8–10° | 照 F4；`knee_floor_gap` 跪姿 0.1、標準 0.5，門檻 ≤ 0.25 |

我在 P1 §6 估的「13–16°」用的是「手臂垂直於身體」的假設；rig 是「手臂鉛直」。真人介於兩者之間，所以 10–32° 兩端都有餘裕。

**附帶發現（重要）**：跪姿伏地挺身時脛骨貼地，踝不在身體線上，`body_line_deg`（肩–髖–踝）在**完全打直時就有 17°**。如果直接沿用，`PU_SAG` 會每一下都誤報。新增 `body_line_knee_deg`（肩–髖–膝），`pu_knee` 與 `pl_knee` 在 catalog 裡把偵測器訊號換成它。

### 2.3 視角掃描（E2）：第一版是錯的

第一版 `tools/view_sweep.py` 的結果是「每個特徵在每個角度都完美」。原因有兩個：

1. 真值是「同一個特徵在無雜訊骨架上的值」——2D 膝角拿自己的透視偏差當真值，當然量不到偏差
2. 雜訊只有逐幀獨立的部分，處方迴圈取 1 秒中位數之後就被平均掉

改成：真值一律是無雜訊 world 3D 的幾何量；雜訊分成「每秒固定的每關節偏差」（模擬 MediaPipe 的深度歧義，取中位數消除不了）與逐幀雜訊。修正後的結論（`docs/mvp/view_sweep.md`，中雜訊 0.05 m）：

| 特徵 | 準的視角 |
|---|---|
| 3D 寬度比（手距、站距） | 幾乎只有正面（深度雜訊直接進比值） |
| **2D 寬度比**（手距 ÷ 肩距、踝距 ÷ 肩距） | **0–55°**：兩個距離都在身體左右軸上，投影一起縮短，比值幾乎不受視角影響，也不依賴深度 |
| 2D 膝角、肘角 | 55–60° 以上 |
| 3D 膝角 | 35° 以上（45° 時 P95 10.4°） |

**E2 的判定：`two_stage`**。45° 時 3D 膝角 10.4° > 8°、3D 站距比 0.48 > 0.15。我另外測了「60° 單一擺位＋2D 比值」的替代方案，也不過（寬站距 2D 比值 0.29）。2D 比值與 2D 角度的可信區間幾乎不重疊，所以**沒有任何單一角度能同時量好深蹲的 K2 與 K3**——兩段式是必要的，不是保守。

⚠ 雜訊模型是我的假設。這份掃描能排除「連理想情況都不行」的視角，不能證明實機一定行；上午 2 的實機結果才是最後依據。

### 2.4 由掃描帶出的設計變更

| 變更 | 原因 |
|---|---|
| K2 改用 **2D 比值**（`hand_width_ratio`、新的 `stance_width_ratio_sh`），3D 比值只留作對照 | 2.3 |
| **側面伏地挺身卡沒有 K2** | 兩手的距離沿著相機深度方向，側面在 2D 看不到、在 3D 又被深度雜訊淹沒。K2 只在窄距卡量 |
| 窄距卡擺位改為 **`oblique_lateral`（45–65°）** | 2D 手距比在 ≤ 55° 準、2D 肘角在 ≥ 55° 準，交集在 55° 附近 |
| 窄距卡**不設 K1** | 斜側時兩手離鏡頭遠近不同，手越寬 2D 支撐線越偏，K1 會跟 K2 互相干擾（測試抓到：手太寬時先說的是「腳放回地上」）。窄距與標準版的傾角本來就相同 |
| 窄距卡 `top_enter` 150°、`descend_enter` 140° | 55° 時手臂打直的 2D 肘角只量到約 157°，原本的 160° 永遠進不了 TOP |
| `SQ_VALGUS` 用 **2D `kasr`**（不是 3D） | 2D `kasr` 在 0–45° 都準，3D 只在正面附近 |
| 視角合約收緊 `knee_angle`（60–90°）、`elbow_angle`（55–90°），放寬 `hand_width_ratio`（0–55°） | 掃描數字；W2 的值是當時的估計 |

### 2.5 處方迴圈與兩段式

`PrescriptionLoop` 是純邏輯（輸入時間、特徵、`RepResult`、「這個 metric 在凍結視角下能不能判斷」），`SetSession` 負責狀態：

```
setup（架機檢核，用 setup_view）→ prescribe（開場指示、量靜態旋鈕）
   →［兩段式：turn（「請轉成側面」，用計數擺位再做一次架機檢核、重新凍結視角）］
   → counting（每一下：K3、K4、K2 漂移）
```

**測試抓到的設計漏洞**：兩段式時，如果使用者在處方確認還沒完成就提前轉身，側面的 2D 站距比是無意義的數字，卻被判為「達標」。修正兩點：(1) 架機檢核任一項沒過的幀不量靜態旋鈕；(2)「暫時量不到」不放行（等到量得到或逾時），只有「這個視角結構上量不到」（合約 off）才放行並記 undetermined。

### 2.6 語音

- 新增 3 句認知軌：`cue_pu_wall`、`cue_sq_chair`（開場）、`cue_turn_lateral`（兩段式轉身）→ cue 庫共 **97 句**（文件寫的 96 句要改）
- W3 的語音庫只載入反射軌，開場指示即使合成了也只會響提示音。改成：認知軌若已合成就載入，缺檔不列為問題。`tools/synth_cues.py --scope all` 就能把 97 句都合成

### 2.7 包 A.1：實機回報 #1（2026-11-21 22:11，`pu_std`）

| 觀察 | 原因 | 處理 |
|---|---|---|
| `[knob] setup incline 84.63 … MISS`，10 秒後逾時 | 架機檢核只看入鏡／距離／水平／視角／光線／人數，**不看姿勢**；檢核在使用者還站著時就通過，處方確認量到的是站姿的支撐線（腳→手腕幾乎鉛直） | 處方確認改成等使用者進入該動作的姿勢（RepFSM 的 posture 閘門）才量；提醒間隔與 10 秒逾時都從「第一次就位」開始算；畫面顯示「請先擺好起始姿勢」 |
| 第 1 下 `TIMEOUT`、ecc 51 s | 逾時後才趴下，FSM 把「從站姿趴下」當成一下的開始 | 同上（就位後才進入計數） |
| 4 下 `HALF_REP`，最低肘角 94–110° | 待確認：真的沒下到底，或視角 68°（側面範圍的邊緣）讓 2D 肘角高估 | 先不改閾值；請求 `plot_trace` 與實際深度的描述 |

新增 `tests/test_prescription_unit.py`（2 個測試）→ **321 passed、2 skipped**。

## 3. 檔案清單

| 類別 | 檔案 |
|---|---|
| 新增 | `catalog/{pushup,squat,plank}.yaml`、`src/coach/catalog.py`、`src/coach/engine/prescription.py`、`src/coach/engine/detectors/{pu_sag,sq_valgus}.py`、`tools/{view_sweep,k1_sweep}.py`、`docs/mvp/{view_sweep.md,view_sweep.json,k1_sweep.md}`、`docs/devlog/v1_pack_a.md`、`docs/runbook_v1_day1.md`、`tests/{test_catalog,test_features_v1,test_detectors_v1,test_prescription}.py`、`tests/v1_helpers.py` |
| 修改 | `src/coach/features/core.py`（+10 個特徵）、`src/coach/sim/rig.py`、`src/coach/source/synthetic.py`、`src/coach/app/{session,live,pipeline,overlay}.py`、`src/coach/audio/bank.py`、`src/coach/engine/detectors/{__init__,base}.py`、`src/coach/core/config.py`、`src/coach/__main__.py`、`config/defaults.yaml`、`knowledge/view_contract.yaml`、`knowledge/cues/{zh_TW,en}.yaml`、`i18n/{zh_TW,en}.yaml`、`.github/workflows/ci.yml`、`CHANGELOG.md`、`tests/{test_detectors,test_overlay,test_audio}.py` |
| 沒動 | `pyproject.toml`、`uv.lock`（沒有新增套件，`uv sync --locked` 照常） |

## 4. 已知限制（寫報告時要誠實說的）

1. **全部旋鈕與偵測器在未站立校準時都是 `degraded`**：凍結視角的信心 = 合約信心 × 0.6（W3 的設計），低於 0.7 → degraded → 安全偵測閾值 × 1.25。上午 2 請先按 `c` 做一次站立校準（見 runbook）。
2. **兩段式深蹲計數時是側面 → `SQ_VALGUS` 依合約不說話**。要在真人資料上驗證膝內夾（05 的 S7），需要另錄一段正面深蹲（runbook §4.3）。
3. 掃描的雜訊模型是假設（2.3）。
4. 分腿蹲「每腳一組」靠使用者自己開兩組；前腳由 3D 自動判斷，沒有語音提示換邊。
5. 棒式 4 張卡只決定擺位、開場與偵測器；合成人偶只有前臂棒式，`pl_knee`／`pl_side`／`pl_long` 的合成測試用的是前臂棒式姿勢。
