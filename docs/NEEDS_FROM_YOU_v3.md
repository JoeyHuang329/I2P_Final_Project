# 給您的回覆（第 3 版）：W3

> 前兩版：[`NEEDS_FROM_YOU.md`](NEEDS_FROM_YOU.md)、[`NEEDS_FROM_YOU_v2.md`](NEEDS_FROM_YOU_v2.md)（保留作歷史紀錄）。
> 照著做的步驟在 [`runbook_w3.md`](runbook_w3.md)。
> 原則不變：**您還沒給的資料，我先用合成資料或初始值頂著，程式照常能跑、測試照常能過**；
> 下面每一項都寫了「現在用什麼頂著」與「您拿到真資料後要改哪裡」。

---

## 0. 一眼看完

| 優先 | # | 項目 | 擋本週嗎？ | 需要同學？ |
|---|---|---|---|---|
| 🔴 | 16 | T3.6 延遲實測的兩張表 | **是**（W3 唯一不能用合成資料替代的驗收） | 否 |
| 🔴 | 13 | 語音引擎選擇（`--list-voices` 輸出） | 是（沒有它只有嗶聲） | 否 |
| 🟠 | 14、15 | 音訊裝置與延遲（`audio_check`、`audio_latency`） | 否 | 否 |
| 🟠 | 8 | 深蹲／伏地挺身擬合結果 | 否（初始值可用） | 自己的先給；同學的 W4 |
| 🟠 | 10 | 黃金錄檔名稱與真實次數 | 否（3 段合成佔位） | 否（只能用您自己的） |
| 🟡 | 9 | 同學 5 分鐘：左右手 + 視角 | 否 | 是 |
| 🟡 | 17–20 | bench、棒式校準、中文字型截圖、W2/W3 devlog | 否 | 否 |

---

## 1. 您已經回覆的，我怎麼處理了

| 您的回覆 | 我的處理 |
|---|---|
| Windows「相機」App 看得到畫面了；不需要 USB webcam | `camera_probe` 結果：index 0 + MSMF 933 ms 開啟（DSHOW 也行但要 3.1 s）。`laptop_demo.yaml` 改成**寫死** `camera: {index: 0, api: msmf}`，開機不再逐一嘗試。您的兩顆鏡頭（`ACER FHD User Facing` 與 Windows Hello 用的 `ACER IR User Facing`）其實都是 USB UVC 介面；index 0 是 FHD 那顆。`setup/06` §2.0 已更新 |
| 背景無人、只有主體一人 | `perception.tier1.num_poses` 預設 **2 → 1**。架機清單的「單人」會顯示 **未檢查（??）**，不擋放行——只找一個人的模型無從得知背景有沒有第二個人，所以誠實顯示「沒看」而不是假裝「通過」。上週「按 `p` 抄 1 vs 2 的數字」改成工具 `tools/bench_infer.py`（runbook §2.1 I），Demo 現場若有人走動再依數字決定 |
| `pytest` 1 failed：`test_mediapipe_backend_fails_loudly_without_model` | 不是程式錯：您設了使用者環境變數 `COACH_MODELS_DIR`，它優先於測試傳入的空資料夾，所以「缺模型要報錯」沒發生。測試現在先移除該變數；並且**所有測試**都改寫到暫存資料夾，不再把測試錄檔寫進您的 `COACH_DATA_DIR` |
| `ssl` OK、`fetch_models` OK | SAC 對策確認有效；W3 新增的 Pillow 也是有簽章的 wheel，應不受影響（若被擋，畫面文字自動退回英文，見 §5） |
| 環境報告：McAfee 的 `mc-sec-plugin-x64.dll` 被 SAC 擋 | 與本專案無關（McAfee 自己的外掛）。已寫進 `setup/06`，以免日後誤判 |
| 環境報告：`ms-teams` 在背景執行 | Teams 可能佔住相機；`setup/06` §2.0 加了「打不開鏡頭先關 Teams」 |

---

## 2. 上一版的 #8、#9、#10：現在用什麼頂著、拿到後怎麼換

### #8 擬合結果 `fit_squat.*`（自己 + 2 位同學）→ 現在加上 `fit_pushup.*`

| | 內容 |
|---|---|
| 現在頂著的 | 深蹲 `knee_angle`：top 165 / descend 155 / bottom 95 / exit 105。伏地挺身 `elbow_angle`：160 / 150 / 90 / 100（`config/defaults.yaml → engine.fsm`）。這是附錄的起點值，合成資料上 7/10 正確，**但沒有真人驗證過** |
| 為什麼重要 | 這份資料回答「標準與半程在這個訊號上分不分得開」。若兩個分布重疊，W5 就必須做個人化閾值——這會改變 W5 的工作量 |
| 您要做的 | runbook §2.1 F、G（深蹲）與 T3.1（伏地挺身）。先用**自己一個人**的資料就好 |
| 怎麼套用 | `fit_fsm.py` 會印出 YAML 片段。**只屬於您的數字** → 貼到 `config/users/s01.yaml`（不進 Git），執行時加 `--user s01`。**要當全體預設** → 等有 3 個人的資料後再改 `defaults.yaml`，並在 devlog 寫理由 |
| 給我什麼 | `docs/devlog/w2_fit/fit_squat.json`、`.md`、`.png`；`fit_pushup.*`（同一資料夾）。同學的資料晚點補上：重跑時把**所有人**的錄檔一起餵進去（輸出檔名固定，會覆蓋；舊結果靠 Git 歷史保留，所以先 commit 自己那一版） |

`config/users/s01.yaml` 的樣子（數字換成擬合結果）：

```yaml
engine:
  fsm:
    squat: {top_enter: 163, descend_enter: 153, bottom_enter: 98, bottom_exit: 108}
```

### #9 同學 5 分鐘測試：左右手 + 視角

| | 內容 |
|---|---|
| 現在頂著的 | 左右手：`tests/test_skeletons.py`、`test_geometry.py` 在合成骨架上證明「不翻轉輸入、`left` 是受試者自己的左」。視角：合成鑽台上 0–90° 每 15° 的誤差測試（`test_view.py`）。**沒有真人資料** |
| 為什麼需要第二個人 | 視角測試要有人站在膠帶上、另一人按鍵與確認；左右手需要有人在鏡頭外確認「他舉的是左手」 |
| 要做的 | ① 同學站好、按 `c` 校準 → 舉**左手**：鏡像開（預設）時畫面中那隻手在**左側**、**藍色**、標 **L**；按 `m` 關鏡像再看一次（那隻手移到右側，但仍是藍色 L）。② `uv run python tools/view_check.py`（7 點）；時間不夠就 `--angles 0 45 90` |
| 給我什麼 | 左右手：是／否（兩種鏡像各一）＋一張截圖。視角：`docs/devlog/w1_view_check/<時間>.md` |
| 結果影響什麼 | 若 45° 誤差 > 15°，W4 的視角合約邊界（`knowledge/view_contract.yaml`）要放寬或改成 degraded；若 90° 的方向號誌反了，是座標約定的錯，我要立刻修 |
| 期限 | W4 結束前（W4 第一次用到「斜側面」的判定）。同學的影像不錄檔：`view_check.py` 只輸出數字 |

### #10 三段黃金錄檔

| | 內容 |
|---|---|
| 現在頂著的 | 3 段**合成**黃金錄檔（只有骨架，沒有影像）：`syn_squat_lateral_7of10`、`syn_pushup_lateral_7of10`、`syn_plank_lateral_2breaks`，`tests/test_golden.py` 每次 pytest 都重播檢查 |
| 規則 | 只用**您自己**的錄檔（同學的同意書到 W5 才涵蓋）；只存骨架（`tier1.npz`），影片不進 repo；預期次數是**您自己數的**，不是系統當時印的 |
| 您要做的 | runbook §2.1 J。建議三段：深蹲 `pattern:FFHFFHFFHF`、伏地挺身 `pattern:FFHFFHFFHF`、棒式 60 秒（照 T3.2 的腳本：塌腰一次、翹臀一次） |
| 棒式的指令 | `uv run python tools/golden.py add "<目錄>" --name s01_plank_lateral_2breaks --expect-breaks 2 --expect-effective <您估的有效秒數> --tol 3 --note "腳本：20s 標準/5s 塌腰/15s/3s 翹臀"` |
| 給我什麼 | 三段的名稱與真實次數（或直接 push：`tests/data/golden/s01_*` 會進 repo，大小約 0.5 MB／段）。`uv run python tools/golden.py check` 的輸出 |
| 合成佔位怎麼處理 | 保留。合成的測「程式邏輯沒退化」，真人的測「真實資料上沒退化」，兩者互補 |

---

## 3. 第 3 週新增的需求

| # | 項目 | 指令 | 用途 |
|---|---|---|---|
| 13 | 語音清單與選定的引擎 | `uv run python tools/synth_cues.py --engine sapi --list-voices` 的輸出；最後選了 sapi / edge / kokoro 哪一個、為什麼 | 有沒有繁中語音決定預設引擎；報告要說「為什麼是這個聲音」 |
| 14 | 音訊裝置 | `uv run python tools/audio_check.py --list` 與 `audio_check.py`（blocksize 256、128 各一次）的完整輸出 | 確認選到 WASAPI；`write→DAC` 與 underflow 決定 `audio.blocksize` |
| 15 | W0 的音訊延遲 | `docs/devlog/w0_smoke/audio_latency_*.json` | 與 14 對照：「我們的播放路徑」比「最陽春的播放」多了多少 |
| 16 | **延遲實測** | `docs/devlog/w3_latency/hs_result.md`、`internal_<錄檔>.md`、`hs_trials.csv` | **W3 驗收的核心數字**。P95 > 200 ms 時我依拆解表決定先動哪一段 |
| 17 | 推論代價 | `docs/devlog/w3_bench/infer_*.md` | `num_poses` 1 vs 2、`lite` vs `full` 的 mean / p95；Demo 前定案 |
| 18 | 棒式的視角信心 | 兩組棒式（不校準、站立校準 `c` 後）終端機的 `[setup] … view frozen at …` 與 `[detect] … view=…` 那幾行 | 合成資料上未校準時信心約 0.4 → `degraded` → 閾值放寬到 10°。真人若也如此，W4 要調信心計算，否則塌腰提醒永遠偏晚 |
| 19 | 中文字型 | 一張有中文架機清單的截圖（按 `s`） | 確認微軟正黑體載入、Pillow 沒被 SAC 擋 |
| 20 | W2、W3 devlog | `docs/devlog/` | 特別是 T2.4 的閾值理由、T3.4 的引擎選擇、T3.6 的結果 |

**v2 仍未結案的**：#6 助教的 GitHub 帳號（已加的話回我「已加」即可）、#11 Windows Studio Effects 的自動取景是否關閉。

---

## 4. 我偏離計畫書／附錄的地方（請確認或駁回）

### A. 計畫書／附錄的錯誤，已修正

| # | 出處 | 問題 | 修正 |
|---|---|---|---|
| 1 | T3.2 棒式以 `hip_angle` 判斷 | 三點內角最大 180°：塌腰與翹臀都是「小於 180」，分不出方向 | 改用**有號**的 `body_line_deg`（+ 塌腰、− 翹臀），合格帶 [−10, 8] |
| 2 | T3.2「總時間／有效時間」 | 沒定義短暫越界怎麼算；逐幀判斷會讓一次抖動就記一次中斷 | 不對稱遲滯：進入 0.6 s、中斷確認 0.4 s、恢復確認 0.6 s；未確認的短暫越界**既不算有效、也不算中斷**（`docs/conventions.md` §7） |
| 3 | T3.1 伏地挺身「直接套用通用 FSM」 | 站著時手臂也是直的：沒有姿勢閘門，趴下、起身的動作會被算成一下 | `posture_feature: incline_deg`、`posture_band: [−40, 45]`；棒式同理（[−35, 40]）。有測試 |
| 4 | 附錄 A 伏地挺身「手墊高 12–35°」 | 若用 `incline_deg`（肩–髖連線），標準伏地挺身頂端就有約 20° | 新增 `support_incline_deg`（腳→手支撐線）。**W6 寫知識庫時用這個** |
| 5 | W1 的視角估計（方法 A：肩寬／髖寬比例） | 躺著時肩寬投影不再代表朝向，方法 A 給出無意義的角度 | 軀幹傾斜 > 55° 時只信 3D（方法 B），信心乘 0.8 |
| 6 | T3.6「端到端延遲 = 一個數字」 | 超標時不知道動哪裡 | 每次提示記錄 `t_frame → t_decided → t_request → t_first_write → DAC`；`latency_report.py` 出拆解表，`latency_hs.py` 出高速攝影總延遲 |

### B. 設計取捨（合理但可討論）

| # | 改動 | 理由 |
|---|---|---|
| 7 | 反射軌語音**預合成**（44 句 × 2 語言），前面加 80 ms 嗶聲 | 即時 TTS 首字延遲不可預測且搶 CPU；嗶聲讓「提醒已發生」在 100 ms 內被聽到，語音內容隨後 |
| 8 | 冷卻 4 s、L0 搶佔 L1–L3、反射軌搶佔認知軌 | 附錄 A 的優先序；冷卻值待 W4 真人測試再調 |
| 9 | 第一個 L0 偵測器（PL_SAG）用最小的 `TimedDetector`，W4 再抽成 `@guarded` | 先有一個具體例子，抽象才不會抽錯 |
| 10 | 時間確認用 `confirm_ms`（時間窗）而非幀數 | 幀率會變（30 → 15 fps 時「3 幀」的意義差一倍） |
| 11 | L0 支線的特徵只算 `body_line_deg` | 只算偵測器真的用到的；W4 依需要加 |
| 12 | Cue 庫 94 句由 `A_knowledge_draft_en.md` §10–§11 轉出；反射軌中文 ≤ 12 字、英文 ≤ 8 words（有測試） | 反射軌超過 1.5 s 就失去「反射」的意義 |
| 13 | 新增依賴 Pillow（畫中文）；找不到字型或 Pillow 被擋時自動改英文 | OpenCV 的 `putText` 不支援中文；寧可退回英文也不要顯示問號 |
| 14 | 建置期 TTS 套件放 `uv` 的 `tts` 群組（`uv sync --group tts`） | 產品執行環境不需要它們；Demo 機器少裝一份就少一個被 SAC 擋的機會 |
| 15 | edge-tts 的授權風險寫進 Limitations | 非官方用戶端、使用微軟線上服務；課程可行，商業化要換 |

---

## 5. 我沒能驗證的部分（請您在實機補上）

我的環境是 Linux、沒有相機、沒有音效卡、沒有 Windows。以下都用假裝置或合成資料測過，**真實行為只有您能驗**：

| 項目 | 我驗到哪裡 | 您要確認 |
|---|---|---|
| SAPI 語音（comtypes） | 程式路徑寫好，未在 Windows 執行過 | `--list-voices` 列得出語音、合成出 44 個 WAV |
| edge-tts | 我的沙箱連不到微軟服務 | 能合成；若校園網路擋，改用 sapi 或手機熱點 |
| Kokoro（Colab） | notebook 寫好，未在 Colab 執行過 | 能跑完；中文聲調實際聽過 |
| 音訊播放（WASAPI、裝置取樣率、延遲時間戳） | 用假的音訊串流驗證排程與搶佔邏輯 | `audio_check.py` 聽得到聲音、無爆音 |
| MediaPipe 對**趴姿**的表現 | 合成骨架上伏地挺身 7/10、棒式計時正確 | 真人側面趴姿時骨架是否穩定、肘角範圍是否如 T3.1 表格 |
| 中文字型（微軟正黑體） | 用 Noto CJK 在 Linux 驗證過繪製流程 | §3 #19 |
| `--flash` 閃框能被手機 240 fps 拍到 | 畫面邏輯有測試 | T3.6 |

有任何一項不如預期，把終端機輸出與 `docs/devlog/env/` 的檔案傳給我即可。
