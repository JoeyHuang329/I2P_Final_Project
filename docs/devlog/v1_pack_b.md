# v1 程式碼包 B：實作歷程（Day 1 下午）

> 2026-11-22 ｜ 分支 `v1`，接在包 A.1（`53ff111`）之後
> 範圍：04 §2「下午 1：程式碼包 B——介面與內容」全部，外加 06 W8 的 T8.6（知識包驗證器）與 T8.7 的一部分（錄播模式、鏡頭重連、開機自檢）提前完成
> 測試：321 → **348 passed、2 skipped**（Linux，約 130 秒）；ruff 全過；Python 佔語言條 93.9%

---

## 1. 範圍界定

| 在這包 | 不在這包 |
|---|---|
| 網頁：首頁（自檢、校準、錄播）、動作頁（兩排卡）、卡片頁、進行中、結算 | 「和標準版比較」紅藍切換（T8.4，W8） |
| `EngineService`：背景執行緒、MJPEG、SSE、鏡頭重連、例外收尾、校準模式、錄播 | 評測工具 `eval_*.py`、`mvp_report.py`（包 C，Day 2） |
| `/health` 開機自檢（9 項，附中文修復步驟） | 30 分鐘重播迴圈（R5，W8） |
| 知識包：schema、驗證器、合併、`validate`/`diff`/`schema` 指令、vanilla 包進 repo | 自錄驅動人偶（T9.1） |
| 建置：肌群圖、示範人偶 GIF、語音合成包裝 | 最終 3 張卡 |
| 評審模式設定檔、一鍵啟動 `.cmd`、`lang_share.py`、CI 新步驟 | |

## 2. 時間線與發現

### 2.1 相依套件

新增 `fastapi`、`uvicorn`、`jinja2`、`python-multipart`（表單）與 dev 的 `httpx`（測試用）。`uv.lock` 一起更新，所以您套用後 `uv sync --locked` 會直接裝好，不需要 `uv lock`。

### 2.2 知識包：把 W8 的驗證器提前做完

原計畫 MVP 只做「最小載入器」（F8），但驗證器本身就是 schema 的一部分，提前做完有兩個好處：(1) 11/26 凍結前組員就能用 `validate` 自查；(2) 網頁的「這是哪些肌肉？」需要知道每塊肌肉的證據等級與出處，合併器反正要寫。

- **vanilla 包轉入 repo** 時依 F8 移除了 `intro_cue`、`exercise`（屬於 catalog），依 F16 在三張深蹲卡的 `review.notes` 註明「負重研究推論到徒手」，並加上第 97 句 `cue_turn_lateral`
- **驗證結果**：0 個硬錯誤、32 個警告。警告全是「主要肌群只有一個出處」（23 個）與幾句過長的認知軌——這正好是組員管線該補的地方
- **測試裡的反例**（`knowledge/packs/_fixtures/bad_pack.yaml`）每一種硬錯誤各放一個；`teammate_ok.yaml` 示範合併時的覆寫與衝突
- 程式碼不能有中文字串（`test_contracts.py`），所以簡體字表與醫療用語放在 `knowledge/kb_rules.yaml`

### 2.3 肌群圖：自己畫，不用外部 SVG

03 §5.3 原本要轉換「MIT 授權的開源人體 SVG」。這個環境連不到外部網站，而且引入第三方圖檔就要處理授權聲明。改成自己設計正反面各約 10 個多邊形（`assets/bodymap/*.json`，200 × 420 座標、左右鏡射）。外觀比真實解剖圖簡化，但 14 個肌群都有對應區塊，「實務」等級加 2 px 虛線框（D6）。見裁決 H2。

### 2.4 示範人偶：發現兩個錯，修好

用同一個合成 rig 產生 2 秒循環的膠囊人偶（原則 11：示範與驗證不可能不一致）。第一版的問題：

1. rig 的座標以髖為原點，做伏地挺身時髖會動，手腕跟著「飄」，椅子對不到手 → 每幀以地面接觸點（腳尖、膝或腳踝）對齊
2. 斜角投影時道具沒有跟著投影，椅子歪到人身上 → 道具也乘上投影係數

`tests/test_build.py` 檢查椅子有畫出來、人偶有在動、棒式是靜態。

### 2.5 EngineService

與 `live.run()` 共用同一批元件（`Tier1Pipeline`、`SetSession`、`make_audio`、`make_recorder`、`audio_stats`），只把 OpenCV 視窗換成「JPEG 影格＋事件佇列」。設計重點：

- **網頁永遠不阻塞引擎**：事件放進每個訂閱者的佇列，滿了丟最舊的；影格只保留最新一張
- **鏡頭中斷**：`CameraSource` 連續 50 幀讀不到就結束迭代；`EngineService` 接手、每 `web.camera_retry_s` 秒重開一次，**同一組繼續**（計數、處方確認、錄檔都不重來）。測試用假的來源工廠模擬「拔掉 → 第一次重試失敗 → 第二次成功」
- **語言切換**：網頁文字立刻換；語音在引擎執行緒內換（避免跨執行緒碰音效卡）
- **校準模式**：首頁按鈕 → 看到人就開始 3 秒校準 → 存 `data/calib/last_standing.json` → 回首頁顯示結果。之後**網頁開的每一組自動載入**這份校準（CLI 仍需 `--calib`，見 H1）

### 2.6 網頁：實際用 Chrome 截圖檢查

用無頭 Chrome 截了首頁、動作頁、卡片頁、進行中、結算頁，發現並修好：

| 發現 | 修正 |
|---|---|
| 樣板全域函式 `lang()` 被卡片頁的變數 `lang` 蓋掉，整頁 500 | 全域函式改名 `get_lang()` |
| 知識包 `Review` 的欄位名 `date` 蓋掉型別 `date`，日期欄位一律驗證失敗 | 改用 `datetime.date` |
| 進行中頁面停在「連線中…」 | 那時沒有任何一組在跑；改成顯示「這一組結束了」 |
| 預覽右上角，處方面板蓋在架機檢核清單上 | 處方面板移到左側中段 |
| 鏡頭擺位圖把趴姿也畫成站姿 | 伏地挺身與棒式畫成長條、頭朝上，角度以頭的方向為準 |
| 自檢表的項目名稱被擠到換行 | 名稱欄不換行 |

### 2.7 乾淨 clone 驗證抓到的漏檔（重要）

打包後在一個全新的 clone 上套用 patch、`uv sync --locked`、跑全部測試，結果 `ModuleNotFoundError: coach.build`。
原因：`.gitignore` 第 8 行是 Python 範本常見的 `build/`，它會忽略**任何層級**叫 `build` 的資料夾，
`src/coach/build/`（建置工具的原始碼）因此從來沒有進版控，我的工作目錄卻一切正常。
修正為 `/build/`（只忽略根目錄的打包產物）。這正是 P2 任務 X2「乾淨環境重現」要抓的那一類問題——
在自己的資料夾裡永遠看不到。之後每個程式碼包交付前都在乾淨 clone 上跑一次全部測試。

### 2.8 開機自檢的設計

鏡頭檢查會真的開一次鏡頭（MSMF 約 1 秒），所以只在首頁載入時由 JS 呼叫 `/health?probe=1`；一組正在進行時不碰鏡頭，直接回報「使用中」。「卡片圖片」會比對建置時的輸入雜湊：改了 catalog 或知識包卻沒重新建置 → 黃燈。`tests/test_build.py::test_committed_images_are_up_to_date` 在 CI 擋住過期的圖。

## 3. 檔案清單

| 類別 | 檔案 |
|---|---|
| 新增（程式） | `src/coach/app/{engine_service,health}.py`、`src/coach/web/{__init__,__main__,app,routes,sse}.py`、`src/coach/kb/{__init__,__main__,schema,validate,merge}.py`、`src/coach/build/{__init__,__main__,musclemap,mannequin,cues}.py`、`tools/lang_share.py` |
| 新增（樣板與靜態） | `src/coach/web/templates/{base,_card,home,exercise,variation,live,summary}.html`、`src/coach/web/static/{app.css,app.js}`、`src/coach/web/static/generated/**`（13 張卡 × 肌群圖 2 張＋人偶 GIF＋靜態 PNG） |
| 新增（資料） | `knowledge/packs/vanilla_v0.yaml`、`knowledge/packs/_fixtures/*.yaml`、`knowledge/{muscles,kb_rules}.yaml`、`assets/bodymap/*`、`config/profiles/judge.yaml`、`tools/setup/start_{coach,judge}.cmd` |
| 新增（測試） | `tests/{test_kb,test_build,test_engine_service,test_web}.py` |
| 修改 | `pyproject.toml`、`uv.lock`、`src/coach/core/config.py`（`web` 區塊）、`config/defaults.yaml`、`src/coach/catalog.py`（知識欄位）、`src/coach/app/overlay.py`、`i18n/{zh_TW,en}.yaml`（約 120 個網頁字串）、`.gitattributes`、`.github/workflows/ci.yml`、`CHANGELOG.md` |

## 4. 已知限制

1. **網頁沒有在真鏡頭上跑過**——所有網頁測試都用合成或重播來源。下午 2 的實機就是在驗這件事
2. **肌群圖是簡化示意**，不是解剖圖；評審若問，回答是「依 EMG 與力學文獻上色，圖形本身是示意」
3. **人偶是參數化的**，動作節奏是餘弦曲線，不像真人；W9 改用自錄驅動（T9.1）
4. **同一時間只能有一組**（單一鏡頭本來就只能一組）；開兩個瀏覽器分頁只會看到同一組
5. **評審模式的閒置回首頁**只在非進行中的頁面生效；進行中頁面不會自己跳走
6. 錄播模式只列出 v1 的錄檔（有變化卡的）；若錄檔沒有存影片，預覽是灰底加骨架
