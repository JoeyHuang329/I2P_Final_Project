# 04 · Docker：W0–W1 不使用

> 您要求「若牽涉 Docker 就仔細說明，沒有牽涉就不用」。結論是**不牽涉**；
> 這一頁只用來記錄這個決定與理由，免得之後有人（包括三週後的您）想「順手容器化」。

## 為什麼不用

| 理由 | 細節 |
|---|---|
| 即時迴圈需要硬體直通 | Windows 上的 Docker Desktop 跑在 WSL2 VM 裡：**攝影機**沒有 USB 直通（要 usbipd 之類的繞路），**音訊**要經過 PulseAudio/WSLg 轉送——這正是您決定不用 WSL 的同一組問題，而且多一層 |
| 延遲預算 | 200 ms 的警告延遲預算裡沒有空間給 VM 邊界與音訊轉送；這會汙染 T3.6 的高速攝影量測 |
| 可重現性已經被 uv 解決 | `uv.lock` 鎖到每個 wheel 的 hash，`models.lock.json` 鎖模型，`env_report.py` 記錄機器狀態——這三樣涵蓋了容器在這個專案能提供的好處 |
| Demo 機是筆電 | 現場不該依賴 Docker Desktop 的啟動、授權、WSL 後端狀態 |
| GPU | W8 的 GPU 工作在 **Colab** 上做；本機 CUDA 直接用 Windows 原生驅動最單純 |

## 什麼時候才值得重新考慮

| 情境 | 可能的作法 | 最早週次 |
|---|---|---|
| 高階 GPU 工作站是共用的 Linux 機器，且別人的環境會干擾您 | 只為 `headless_eval` 做一個 CUDA base image（無相機、無音訊） | W8–W9 |
| 需要把離線評測交給別人跑（助教、組員） | 同上；或直接給 `uv sync --locked` 指令 | W9 |
| Tier-3 的網格模型依賴非常難裝（特定 CUDA / PyTorch 組合） | 在 Colab 用 notebook 處理即可，**仍然不需要 Docker** | W8 |

若真的需要，原則是：容器只跑 **離線、headless** 的東西；即時迴圈（相機 + 音訊 + UI）永遠在 Windows 原生。
