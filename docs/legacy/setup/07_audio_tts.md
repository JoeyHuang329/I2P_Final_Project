# 07 · 音訊與語音合成（W3）

> 反射軌語音（L0/L1 警告、處方的「再高一點」）在**建置期**預先合成成 WAV，產品執行時只播放、不合成。
> 理由：即時 TTS 的首字延遲從數十毫秒到 1–2 秒不等，而且會和姿態模型搶 CPU/GPU——
> 200 ms 的安全警告不能建立在不可預測的東西上。反射動作應該查表，不應該生成。

## 1. 一次性設定（約 20 分鐘）

```powershell
cd D:\Projects\coach
uv sync --group tts                                   # 建置期 TTS 套件（edge-tts、comtypes）；產品環境不需要
uv run python tools/audio_check.py --list             # 輸出裝置一覽（* = 該 host API 的預設）
```

### 1.1 輸出裝置

您的環境報告顯示預設輸出是 **耳機（AT2020USB-X）**——USB 音訊介面，延遲表現通常很好。

| 情況 | 建議 |
|---|---|
| 用 AT2020USB-X 的耳機孔 | 維持預設（`audio.device: null`） |
| 要用筆電喇叭（Demo 現場讓觀眾聽到） | `laptop_demo.yaml` 加 `audio: {device: "Speakers"}`（名稱片段，照 `--list` 的實際名稱） |
| **藍牙耳機／喇叭** | **不要用來量延遲**：藍牙編碼多 150–250 ms，T3.6 會直接不及格 |

`audio.hostapi: auto` 在 Windows 上會選 **WASAPI**（共享模式），比 MME 低約 50–100 ms。取樣率自動用裝置的混音
取樣率（通常 48 kHz），語音檔在載入時重取樣，播放時不做任何運算。

### 1.2 Windows 音效設定

- 設定 → 系統 → 音效 → 選輸出裝置 → **音訊增強：關閉**（增強效果會加處理延遲）
- 不需要開「獨佔模式」——我們用共享模式，避免搶走其他程式的聲音

### 1.3 驗證

```powershell
uv run python tools/audio_check.py                    # 播 3 句；印出 request→write、write→DAC
uv run python tools/audio_check.py --blocksize 128    # 試更低延遲；爆音就回到 256
uv run python tools/audio_check.py --hostapi MME      # 對照組（報告用）
```

| 看什麼 | 期望 |
|---|---|
| `[audio] Windows WASAPI | 耳機 (AT2020USB-X) | 48000 Hz` | 選對裝置 |
| `request→write` | ≤ 一個 blocksize（256 @ 48 kHz ≈ 5 ms） |
| `write→DAC` | 10–30 ms（WASAPI）；MME 常見 60–120 ms |
| `underflows: 0` | 有數字 → blocksize 改大 |

把選定的值寫進 `config/profiles/laptop_demo.yaml`：

```yaml
audio: {hostapi: auto, device: null, blocksize: 256}
```

## 2. 合成反射軌語音

### 2.1 選引擎

| 引擎 | 音質 | 離線 | 安裝 | 何時用 |
|---|---|---|---|---|
| `sapi` | 普通（機器感） | ✅ | 免裝；繁中需要「中文（台灣）」語音 | **先試這個**：完全離線、零依賴 |
| `edge` | 好（神經語音 HsiaoChen / Aria） | 建置期需網路 | `uv sync --group tts` | sapi 不滿意時 |
| `kokoro` | 好（Apache-2.0 本機模型） | ✅（Colab 上） | 需 PyTorch → 用 `notebooks/02_synth_cues_colab.ipynb` | 想要「完全開源」的敘事時；中文聲調請實際聽過 |
| `tone` | 不是語音（短旋律） | ✅ | 免裝 | 只為了讓音訊管線端到端可測 |

**三種真語音都只在建置期需要**；產品執行時讀的是 WAV，所以 Demo 現場完全離線。

### 2.2 安裝繁中語音（給 `sapi`）

設定 → 時間與語言 → 語言與地區 → 若清單沒有「中文（台灣）」先「新增語言」→ 點「中文（台灣）」旁的 ⋯ →
語言選項 → **語音**（Speech）下載。完成後：

```powershell
uv run python tools/synth_cues.py --engine sapi --list-voices
```

看到 `lang=404` 的語音（例：Microsoft Hanhan、Yating、Zhiwei）就可以合成。`OneCore` 類的語音若合成失敗，
改用 `SAPI5` 類的那一個（`--voice Hanhan`），或改 `--engine edge`。

### 2.3 合成與驗證

```powershell
uv run python tools/synth_cues.py --lang all --engine sapi          # 或 --engine edge
uv run python tools/synth_cues.py --verify                          # 兩個語言都要 0 missing / 0 stale
```

輸出在 `$env:COACH_DATA_DIR\cache\audio\{zh_TW,en}\`，每句一個 WAV + `manifest.json`。

- 每句會自動**去掉開頭靜音**（TTS 常墊 50–300 ms 空白，會直接算進延遲）、正規化、淡入淡出
- **超過 1.5 s 的反射軌會警告**：去 `knowledge/cues/*.yaml` 把那句改短，再合成一次
- 改了 cue 文字卻沒重新合成 → 開機時顯示 `stale`；仍會播舊的錄音，但錄 Demo 前要清空
- 只想重做某個語言：`--lang zh_TW`；全部重做：`--force`

### 2.4 授權論證（寫進 README）

TTS 只在建置期產生音檔；音檔存在本機資料快取，不隨程式碼發行。edge-tts 是非官方的用戶端程式庫，
使用微軟線上語音服務——課程專案可行，商業化時要改用正式授權的服務或 Kokoro（Apache-2.0）。
這一條與 SMPL 授權一起放進 W10 的 Limitations。

## 3. 執行中

| 鍵 | 作用 |
|---|---|
| `a` | 聲音開關（關掉時事件照樣記錄，回放分析不受影響） |
| `l` | 切換語言；畫面與語音一起換 |

CLI：`--no-audio`（不出聲）、`--lang en`、`--flash`（T3.6 量測用的螢幕閃框）。

## 4. 疑難排解

| 症狀 | 解法 |
|---|---|
| `[audio] cannot open output device` | `audio_check.py --list` 找編號，`--set audio.device=<編號>`；或 `--set audio.hostapi=MME` |
| 開機顯示 `44 missing` | 還沒合成：§2.3 |
| 只聽到「嗶」沒有語音 | 該 cue 缺檔或損毀（`--verify` 會列出），重新合成 |
| 爆音、斷音 | `audio.blocksize` 改 512；關掉其他吃 CPU 的程式 |
| 中文唸成英文發音 | 選到英文語音：`--list-voices` 確認 `lang=404` 的語音存在 |
| edge：`No server date in headers` / 連線錯誤 | 網路擋了微軟語音服務（校園網路常見）；換網路或用 sapi |
