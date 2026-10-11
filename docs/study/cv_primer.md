# T0.6 CV 補課（6 h）——每個概念都對到本 repo 的一段程式

> 原則（04 附錄 B）：這個專案需要的是**幾何**，不是 CNN。下面四個主題各配：讀什麼 → 對應程式 → 動手驗證。
> 最後的 8 題自我檢核答得出來，W1 的程式就讀得懂。

## 1. 旋轉矩陣、正交化、右手系（2 h）

**讀**：任一線代複習的「正交矩陣」「行列式 = ±1 的意義」「Gram–Schmidt」；OpenCV 文件的相機座標系。

**對應程式**：`src/coach/geometry/frames.py::body_frame`

```
up      = unit(肩中 − 髖中)
right   = unit(右髖 − 左髖 − (·)up)      ← Gram–Schmidt：去掉沿 up 的分量
forward = up × right                      ← ISB：X = Y × Z
R       = [forward; up; right]            ← 列向量；det(R) = +1
```

**動手**：
```powershell
uv run python -c "from coach.sim.rig import *; from coach.geometry.frames import *; from coach.perception.skeletons import MEDIAPIPE33 as J; import numpy as np; p=render(RigParams(yaw_deg=30)); b=body_frame(p.kp3d,J); print(np.round(b.R,3)); print(np.linalg.det(b.R))"
```
把 `forward = up × right` 改成 `right × up` 再跑 `uv run python -m pytest tests/test_geometry.py`——看哪些測試紅、為什麼。

## 2. 針孔相機與透視（2 h）

**讀**：Hartley & Zisserman 第 6 章前半，或任何 CV 課 Lecture 2–3：`u = f·X/Z + cx`。重點是「深度 Z 無法從單張影像唯一還原」。

**對應程式**：`src/coach/sim/rig.py::render`（就是一個針孔相機），`geometry/calibration.py::shoulder_torso_ratio_2d` 的 docstring。

**動手**：在 `render` 中把 `distance_m` 從 3.0 改成 1.5，再跑 `tests/test_view.py`。
近距離時透視變強，側面視角的遠側肩膀「往畫面中心掉」更多——這就是為什麼肩寬只取「垂直於軀幹軸」的分量。

**延伸到 W8**：單目 3D（MediaPipe world、網格模型）的 z 都是「學出來的猜測」，所以本 repo 的策略是
**3D 做決策（座標系、方向），2D 做量測（角度）**（04 §3.6）。

## 3. 姿態估計範式（1 h，只需概念）

| 概念 | 一句話 | 和本專案的關係 |
|---|---|---|
| top-down vs bottom-up | 先框人再找點 vs 先找所有點再分組 | MediaPipe = detect-then-track（單人、穩定） |
| heatmap vs 回歸 vs SimCC | 輸出熱圖取峰值 / 直接回歸座標 / 分軸分類 | RTMPose 用 SimCC（W8） |
| visibility vs presence | 點被遮住的機率 vs 點在畫面內的機率 | `PoseFrame.vis` 取 visibility；左右融合用它加權 |
| world landmarks | 以髖為原點的公尺座標（深度是回歸出來的） | `PoseFrame.kp3d`，見 §2 |

## 4. 時序濾波：延遲與平滑的取捨（1 h）

**讀**：Casiez et al., "1€ Filter", CHI 2012（4 頁，含互動 demo）。

**對應程式**：`src/coach/filtering/one_euro.py`；`tests/test_one_euro.py`

**動手**：
```powershell
uv run python tools/knee_curve.py --synthetic --set filtering.one_euro.beta=0
uv run python tools/knee_curve.py --synthetic --set filtering.one_euro.beta=4
```
比較兩張圖下半部的殘差：beta=0 時殘差隨動作週期擺盪（= 延遲），beta=4 時只剩高頻雜訊。

**本 repo 的兩個細節**（都是讀程式時容易忽略的）：
1. 先除以軀幹長再濾波 → `beta` 的單位是「軀幹長/秒」，跟解析度無關。
2. 速度用**原始**前後差分（與 Casiez 參考實作一致）；若用濾波後的前值，速度會被延遲放大、`beta` 行為失真。

## 自我檢核（8 題）

1. 為什麼 `det(R) = −1` 的「座標系」不能拿來把點轉到人體座標？
2. `cross(右, 上)` 指向前還是後？用右手比一次。
3. 1280×720 影像，正規化座標中 dx = dy 的線段，在像素空間與水平夾幾度？
4. 相機在髖高、距離 2.5 m，人側站。遠側肩膀在影像中比近側肩膀高還是低？為什麼？
5. 為什麼重力方向只能在站立時估、而且之後要鎖定？
6. MediaPipe VIDEO 模式為什麼要求時間戳嚴格遞增？我們怎麼保證？
7. One Euro 的 `mincutoff` 與 `beta` 各自主要影響「靜止」還是「快速」時的行為？
8. 左右融合兩側可見度都低於門檻時，函式回傳什麼？為什麼不回傳 0 或 NaN？

<details><summary>參考答案</summary>

1. det = −1 是鏡射，不是旋轉；轉過去的點左右會對調。
2. 後。（ENU：E × U = −N）
3. atan(1280/720) ≈ 60.6°（不是 45°）。
4. 低（較接近畫面中心）：較遠 → Z 大 → |y|/Z 小 → 往主點靠近；肩膀在光軸上方，所以看起來「往下掉」。
5. 假設是「站立時軀幹 ≈ 鉛直」；伏地挺身/棒式時不成立，更新會把重力拉成水平。
6. 它內部做時序追蹤；同一毫秒兩幀會拋例外。backend 以 `max(ts_ms, last+1)` 保證。
7. mincutoff → 靜止（抖動）；beta → 快速（延遲）。
8. `(None, 0.0)`。0 會被當成真的角度；NaN 會在下游比較時靜默為 False——兩者都會產生幽靈警告。
</details>
