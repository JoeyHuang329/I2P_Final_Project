# 給您的回覆：我需要您提供的東西、我改了計畫書的哪些地方、以及我沒能驗證的部分

> 2026-10-11 ｜ 對應本次交付的 W0–W1 程式碼（`coach/`）
> 閱讀時間約 10 分鐘。**§1 是我需要您回覆的**；§2 是我偏離計畫書的地方（請確認或駁回）；§3 是誠實的未驗證清單；§4 是 W1 結束後請寄給我的東西。

---

## 1. 我需要您提供／回覆的（依急迫度）

### 🔴 W0 開始前（5 分鐘就能回）

| # | 問題 | 為什麼需要 | 預設（不回就這樣做） |
|---|---|---|---|
| 1 | **筆電型號、Windows 版本（`winver`）、有沒有 D 槽** | `bootstrap.ps1` 預設 `-Root D:\proj`；沒有 D 槽要改成 C | `D:\proj` |
| 2 | **攝影機：筆電內建還是 USB webcam？型號？** | 很多內建鏡頭在 720p 只給 15 fps 或不支援 MJPG；這決定 T0.1 會不會一開始就紅 | 先試內建，失敗再換 |
| 3 | **開發用的 GPU 工作站是 Windows 還是 Linux？能不能 clone 私有 repo？** | 決定 CI 矩陣與第二台機器的 env_report 比對方式 | 兩種都支援 |
| 4 | **GitHub 帳號名稱、repo 要叫什麼、要不要讓助教看得到** | `gh repo create` 與 README 的連結 | `coach`，private |

### 🟠 W1 結束前

| # | 問題 | 預設 |
|---|---|---|
| 5 | 課程對程式碼註解語言有沒有規定？目前：**程式碼內字串全英文**（測試強制），**註解與 docstring 用中文**（方便您讀），devlog 中文 | 維持；W10 只把 README 英文化 |
| 6 | 本機 Python 釘 3.11（照計畫書）。mediapipe 1.1.0 其實也支援 3.12；要不要升？ | 維持 3.11，W8 前不動 |
| 7 | One Euro 預設 `beta` 我從計畫書的 0.7 改成 4.0（理由 §2-⑨）。您要先用 0.7 跑一週再比嗎？ | 4.0，W1 T1.3 用真實錄影重掃後定案 |
| 8 | 願不願意在 W1 找一位同學做 5 分鐘的「左右約定」與「0/45/90° 站位」測試？ | 您自己做即可，但第二個人的體型能多抓一類錯 |

---

## 2. 我偏離計畫書／附錄的地方（每一條都有理由，請確認或駁回）

### A. 我認為是**計畫書的錯誤**、已修正的（強烈建議接受）

| # | 計畫書寫的 | 問題 | 本 repo 的做法 | 守門測試 |
|---|---|---|---|---|
| ① | T1.4 `body_frame`：x 左→右、y 髖→頭、`z = x × y` 註解為「背→前」 | `cross(右, 上)` 指向**後方**。轉圈測試看不出來（一樣平滑，只差 180°），之後視角合約全錯 | 採 ISB 慣例：**X 前、Y 上、Z 右**，`前 = cross(上, 右)`，右手系 | `test_forward_axis_points_at_camera_when_facing_it` |
| ② | 各處在 `kp2d`（各自除以 W、H 的正規化座標）上算角度 | 16:9 影像中 x、y 單位不同：像素空間 45° 的線段會被算成 61° | `PoseFrame` 加 `image_wh`，一律用 `kp2d_px()` 算幾何 | `test_aspect_ratio_matters` |
| ③ | T0.5 Colab：`np.random.rand(3000,33,3)` 量 50 MB 上傳 | 實際約 1.2 MB 且可壓縮，量不到真實速度 | `tools/make_bench_file.py`：50 MB 不可壓縮隨機位元組 + SHA-256 | — |
| ④ | T0.2「MediaPipe 當天就能跑」 | **mediapipe 1.x 已移除 `mp.solutions`**，只剩 Tasks API，需要另外下載 `.task` 模型 | `tools/fetch_models.py` + `models.lock.json`（SHA-256 鎖定，因官方網址指向 `latest`） | `test_mediapipe_backend_fails_loudly_without_model` |
| ⑤ | 依賴清單同時有 `opencv-python` | mediapipe 依賴 `opencv-contrib-python`；兩者並存會互相覆蓋 `cv2` | 只留 contrib；`env_report` 與 `bootstrap` 會偵測並警告 | — |
| ⑥ | 附錄 B §2：在套件 `__init__.py` 放 Registry 的明確 import | 實際造成循環 import（sim → perception → source → sim） | 移到 `src/coach/plugins.py::load_all()`，精神不變（明確清單、不掃目錄） | `test_registries_populated_by_explicit_list` |
| ⑦ | 附錄 B §12 `test_no_cjk_string_literals_in_src` 用逐行 regex | 會誤判多行 docstring 中間行、抓不到跨行字串 | 改用 AST，排除 docstring | `test_no_cjk_string_literals_in_src` |

### B. 我做的**設計改動**（合理但屬於取捨，請過目）

| # | 改了什麼 | 為什麼 |
|---|---|---|
| ⑧ | `PoseBackend.infer(raw: RawFrame)`，不是 `infer(bgr, ts)`；`RawFrame` 帶 `frame_idx` 與 `truth` | backend 需要影像尺寸（②）、`frame_idx`（附錄 C §4.1 的影片/npz 對齊問題，提前解決）、合成真值。三個需求一次到位，之後不用再改簽章 |
| ⑨ | One Euro 在「**軀幹長單位**」下濾波，`beta` 預設 4.0；速度用原始前值差分 | `beta` 的意義依賴速度單位，原計畫沒定義單位。合成深蹲掃描：beta 0.7 → 延遲約 100 ms、4.0 → 約 33 ms（靜止抖動 0.38° → 0.66°）。速度改用原始前值是對齊 Casiez 參考實作 |
| ⑩ | 方位角 A 法：肩寬取「**垂直於 2D 軀幹軸**的分量」÷ 2D 軀幹長；不用兩肩歐氏距離 | 相機在髖高時，側面視角遠側肩膀因透視下沉十幾 px，歐氏距離讓 90° 被估成約 80°。同時對翻滾角免疫、對站距免疫 |
| ⑪ | 方位角 B 法在校準後把面向向量**投影到重力水平面**；融合時依軀幹前傾把權重從 A 移到 B | 深蹲前傾 + 相機翻滾會讓 B 偏約 3°；前傾也讓 A 偏小（最多 17°）。修正後合成測試（無雜訊、翻滾 7°）：站立最大誤差 0.1°，深蹲中最大 9.8° |
| ⑫ | **建議**（尚未實作，屬 W2）：視角在 READY/站立相位估計並**凍結到該組結束** | 深蹲底部正是 A、B 兩法都最不可靠的時刻；04 §1.1 也說 Q2 只需「開始時」回答 |
| ⑬ | 校準會拒絕「側面站」（`not_facing_camera`）與「相機歪 > 15°」（`not_upright`），失敗原因是機器可讀代碼 | 側站校準會讓參考肩寬比錯，之後所有方位角偏小——而且不會報錯 |
| ⑭ | 能力集合多一個 `foot`（骨架有腳跟/腳尖點） | W4 的 `SQ_HEEL` 可寫 `requires: [foot]`，W8 切 RTMPose(COCO-17) 時自動關閉，與 `skeletons.requires()` 雙保險 |
| ⑮ | Config 的偵測器放在 `engine.detectors`（附錄 B 的 `AppCfg` 放在頂層 `detectors`） | 01 §10.2 的 YAML 骨架就是 `engine.detectors`，以它為準；兩份文件原本不一致 |
| ⑯ | 套件名 `coach`（`src/coach/`），不是附錄 B 的 `from src.core ...` | 計畫書的指令是 `python -m coach`；`src.` 當套件名會讓工具與測試的匯入路徑各自為政 |

### C. 原計畫任務的替換（因為您的限制）

| 原任務 | 替換為 | 影響的其他文件 |
|---|---|---|
| T0.1 的「WSL 對照截圖」 | **DSHOW vs MSMF**（相機）+ **MME vs DirectSound vs WASAPI 聲學迴路量測**（`tools/audio_latency.py`） | 待查證清單 §4.1 改成「以 host API 對照驗證」；報告論述改為「為什麼選 DSHOW + WASAPI」 |
| T0.2 conda | uv + `uv.lock` | 執行計畫 T0.2、附錄 B 的指令 |
| Docker | 不使用（理由見 `docs/setup/04_docker.md`） | — |

### D. 我在讀計畫書時發現、但**屬於 W2 以後**的問題（先記下，到時再處理）

1. **`FineBackend` 介面兩份文件不一致**：執行計畫下部 T8.1 是 `infer()` 抽象 + `infer_batch()`；附錄 C §2 是 `infer()`/`infer_session()` 皆有預設 + `mode` 屬性。附錄 C 的版本才對（批次型不該被迫實作逐幀 `infer`）。W8 以附錄 C 為準。
2. **附錄 C §6.1 `ingest_offline.py`** 用浮點 `source_ts` 當 dict key 對齊 rep 區間——浮點相等比較很脆弱，且 O(N×reps)。W8 改用 `frame_idx`（本次已在 `RawFrame` 預留）。
3. **計畫上部 T1.6 驗收只有 0/45/90 三點**，但待查證清單 §3.3 要 0–90 每 15°。`tools/view_check.py` 預設跑 7 點，兩邊都滿足。
4. **附錄 B §10 `SessionRecorder.add()` 中 `self.q.put(("event", e))` 是阻塞呼叫**，佇列滿時會卡住主迴圈，與它自己的設計原則矛盾。W2 寫 Recorder 時改成 `put_nowait` + 計數。
5. **附錄 A `squat_heel_elevated` 的 `axis: incline`**：腳跟墊高改變的是踝背屈與軀幹角度，與伏地挺身「傾角軸」（身體長軸對重力）語意不同。目前深蹲沒有其他 incline 變化，所以「同軸互斥」不會實際出錯；但它的驗證量是 `torso_lean_deg`（軸 4 的量），將來若加入「前傾蹲」之類的軸 4 變化，兩者在幾何上互相矛盾卻不會被同軸規則擋下。W6 錄入知識庫前建議再討論軸的歸屬。

---

## 3. 我**沒能**驗證的部分（請您在 W0 實機補上）

我的工作環境是 Linux 雲端沙箱：**沒有 Windows、沒有攝影機、沒有喇叭/麥克風，而且無法下載 Google 的模型檔**。因此：

| 項目 | 狀態 | 我做了什麼來降低風險 |
|---|---|---|
| 全部幾何、濾波、config、管線 | ✅ 103 個測試全綠（Linux, Python 3.11） | 合成真值測試台 |
| `uv.lock` 在 Windows 可解析 | ✅ 已確認 lock 內含 `mediapipe-1.1.0-…-win_amd64.whl` 等 Windows 輪子 | CI 會在 windows-latest 驗證 |
| 即時視窗（OpenCV imshow、疊圖、HUD） | ✅ 在虛擬顯示器（Xvfb）上以合成來源跑過、截圖目視過 | — |
| `tools/view_check.py` 整個流程 | ✅ 合成模式跑過（0/45/90 誤差 0.2°） | — |
| **MediaPipe backend 實際推論** | ❌ 無法下載模型 | 寫了 `@pytest.mark.model` 測試，您下載模型後會自動執行 |
| **攝影機來源、smoke_test、record_clip** | ❌ 無攝影機 | 程式依 OpenCV 5.0 API 撰寫；DSHOW/MSMF 在非 Windows 自動降為 ANY |
| **audio_latency、smoke_test 的音訊** | ❌ 無 PortAudio/音訊裝置 | Windows 版 sounddevice 輪子內建 PortAudio |
| **`bootstrap.ps1`** | ❌ 無 Windows 可執行 | 已存為 UTF-8 with BOM + CRLF（PowerShell 5.1 讀中文註解的必要條件）；每一步都可手動照 `docs/setup/01–03` 做 |
| Colab notebook | ❌ 未在 Colab 執行 | 結構簡單（6 個 cell），JSON 格式已驗證 |

**所以 W0 的第一個小時，請依序跑以下指令，任何一步失敗就把完整錯誤訊息貼給我：**

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1
uv run pytest -m model                    # 模型下載後，MediaPipe 實際推論
uv run python tools/smoke_test.py         # 攝影機 + 音訊
uv run coach                              # 即時視窗；按 c、p、r、m 各一次
```

---

## 4. W1 結束後請寄給我的東西（我據此寫 W2 的程式與調整估時）

| 檔案 | 用途 |
|---|---|
| `docs/devlog/w0_smoke/*.json`（DSHOW 與 MSMF 各一）+ `audio_latency_*.json` | 決定 W3 音訊架構的 host API 與 blocksize |
| `docs/devlog/w0_knee/w0_squat_side.{png,json}` | W2 FSM 閾值的起點；看真實 MediaPipe 雜訊長相 |
| `docs/devlog/w1_beta_*/` 的掃描結果與您定案的 beta | 確認 One Euro 預設值 |
| `docs/devlog/w1_view_check/*.md` | 視角合約邊界是否要調整（附錄 A §10） |
| `turn.png`（`tools/plot_trace.py` 的輸出） | 確認背對相機區段的行為 |
| `docs/devlog/env/*.md`（筆電 + 工作站） | 兩台機器是否一致 |
| `w0_colab_result.json` | W8 上傳模式（full / subsampled / keypoints_only） |
| 一段 30 秒的深蹲原始影片（若您願意，傳到我能讀的地方即可；不願意就只給 csv） | 我可以在合成測試台旁邊放一組「真實雜訊」回歸測試 |
| W0–W1 實際花費時數（每個任務） | 依實際速度重估 W2–W5（裁決 7 的精神：W1 後估時會準很多） |

---

## 5. 一段給您的話

W1 程式碼裡最有價值的不是任何一個函式，而是 `sim/rig.py` 這個「已知答案的考卷」。
計畫書原本只能用「站在鏡頭前看起來對不對」來驗收幾何，而上面 §2-A 的 ①②⑩ 三個錯誤，
**每一個在目測下都看起來是對的**。之後每週新增的模組（FSM、偵測器、處方驗證器），
請先在測試台上寫一個有真值的測試，再上實機——這會是您報告裡「我們怎麼知道它是對的」那一頁的骨幹。
