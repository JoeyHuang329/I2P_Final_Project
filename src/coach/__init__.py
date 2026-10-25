"""coach — single-camera bodyweight-training coach.

套件版面（W1）：
    core/        Registry、Config、Profiler、Capabilities、路徑
    perception/  感知契約（PoseFrame）、骨架具名索引、Tier-1 backends
    source/      FrameSource：camera / video / synthetic
    filtering/   One Euro（穩定支線 + L0 延遲支線）
    geometry/    角度、人體座標系（ISB）、尺度、重力/翻滾角、視角估計
    app/         Tier-1 管線組裝、除錯用即時視窗、疊圖
"""

import os as _os

# 必須在任何 `import cv2` 之前：MSMF（內建 MIPI 鏡頭走的 API）開啟相機常要 5–20 秒，
# 關掉硬體轉換後通常降到 1–2 秒。用 setdefault，使用者環境變數可覆寫。
_os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

__version__ = "0.3.0"
