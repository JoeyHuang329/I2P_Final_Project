# 座標與符號約定（全專案唯一版本）

> English: [`docs/en/conventions.md`](en/conventions.md)（兩者衝突時以本頁為準，並同步修正英文版）

> 新增任務 T1.8 的產物。計畫書提醒「前置鏡頭的鏡像問題會害你在 Demo 當天左右不分，現在就決定一個約定並寫成常數」——
> 這份文件就是那個約定，`tests/` 裡有對應的測試守著每一條。任何程式與文件若與本頁衝突，以本頁為準並修正對方。

## 1. 左右

| 約定 | 內容 | 守門測試 |
|---|---|---|
| `left` / `right` | 一律指**受試者本人**的左右（解剖學約定），與畫面左右無關 | `test_skeletons.py` |
| 輸入影像 | **永遠不翻轉**。`RawFrame.bgr` 是相機原始方向 | `test_forward_axis_points_at_camera_when_facing_it` |
| 鏡像 | 只在**顯示**時發生（`geometry.mirror_display`，預設開，像照鏡子） | 目視：左手藍色、標 L |

原因：MediaPipe 依影像內容判斷左右。若先翻轉再推論，所有 `*_left` / `*_right` 會整批對調，
而且一切看起來都「很正常」——直到膝內扣只在某一側被偵測到。

**W1 驗收動作**：站在鏡頭前舉起您的**左**手，畫面上舉起的那隻手必須是**藍色**並標 **L**（鏡像開或關都一樣）。

## 2. 三個座標系

| 名稱 | 原點 | 軸 | 單位 | 來源 |
|---|---|---|---|---|
| 影像正規化 `kp2d` | 左上角 | x 右、y 下，各自除以 W、H | 無 | MediaPipe 輸出 |
| 影像像素 `kp2d_px()` | 左上角 | x 右、y 下，**等比例** | px | `PoseFrame.kp2d_px()` |
| 相機 / MediaPipe world `kp3d` | 髖中點 | x 右、y 下、z 遠離相機（OpenCV 慣例） | 約公尺 | MediaPipe world landmarks |
| 人體（ISB） | 髖中點 | **X 前、Y 上、Z 右**，右手系 | 公尺 | `geometry.frames.body_frame` |

- **所有 2D 角度與距離都用 `kp2d_px()`**。正規化座標在 16:9 下 x、y 單位不同，45° 會被算成 61°（`test_aspect_ratio_matters`）。
- ISB = International Society of Biomechanics 的骨盆/軀幹座標建議（Wu et al., 2002）。報告中可直接引用。
- 計畫書 T1.4 的「x 左→右、y 髖→頭、z = x × y 是背→前」有誤：`cross(右, 上)` 指向**後方**。本 repo 改用 ISB：`前 = cross(上, 右)`。

## 3. 角度符號

| 量 | 0 的意義 | 正值的意義 | 範圍 |
|---|---|---|---|
| 方位角 φ（視角） | 正對相機 | 受試者的**前方朝畫面右側**（相機看到他的左側身）；腳下膠帶的 + 方向 = 受試者轉向自己的左手邊 | −180…180 |
| 翻滾角 roll | 相機水平 | 影像中站立的軀幹「頭往畫面右邊倒」（等效相機逆時針傾斜） | — |
| `rotate2d(deg)` | — | 畫面上**順時針**（因為 y 向下） | — |
| `torso_lean_deg` | 軀幹鉛直 | 偏離鉛直多少（不分前後） | 0…180 |
| `incline_deg` | 肩髖連線水平 | **肩高於髖**（手撐高） | −90…90 |
| `body_line_deg`（W2） | 肩–髖–踝成一直線 | **髖往下垂**（塌腰）；負 = 髖翹高 | −180…180 |
| `hip_knee_dy`（W2） | 髖與膝同高 | **髖低於膝**（以大腿長為單位） | 約 −1…+0.5 |
| `heel_lift`（W2） | 腳跟與腳尖同高 | **腳跟高於腳尖**（以足長為單位） | 約 −0.3…+1 |

## 4. 時間

- `RawFrame.ts`、`PoseFrame.ts`：`time.perf_counter()` 秒（camera）；影片來源為影片時間 `frame_idx / fps`。
- `FinePoseFrame.source_ts`（W8）描述的是「哪一瞬間的身體」；延遲與資料齡一律用它。
- MediaPipe VIDEO 模式的時間戳必須嚴格遞增（毫秒整數），backend 內部保證。

## 5. 正規化尺度

- 長度類特徵除以**軀幹長**（肩中點–髖中點）的 5 秒滾動中位數。
- One Euro 在「軀幹長單位」下濾波 → 速度單位是**軀幹長/秒**，`beta` 與解析度、站距無關。

## 6. 可見度

- `vis < filtering.min_visibility`（0.5）的關鍵點不更新濾波器（沿用上一個估計）。
- 左右融合兩側都不可信時**回傳 None**，下游必須處理；禁止 `nan_to_num`。

## 7. 計數與錄檔（W2）

| 約定 | 內容 |
|---|---|
| 一下的時間 | 離心 = 最後一次在頂端（≥ `top_enter`）→ 訊號最低點；底部停留 = 停在「最低點 + 5°」內的時間；向心 = 最低點 → 回到 ≥ `top_enter` |
| 次數 | `reps_attempted` = 所有結算的下（含無效）；`reps_valid` = 原因清單為空者；`RepResult.index` 從 1 開始，按嘗試編號 |
| 無效原因 | `HALF_REP` / `BOUNCING` / `TOO_FAST` / `LOST_TRACKING` / `TIMEOUT` / 姿勢條件碼（`features/core.py` 的 `POSTURE_CODES`，如 `KNEE_BENT`）/ 違規碼（如 `SQ_VALGUS`）；`LOST_TRACKING` 只代表沒有骨架或必要關節看不到；半程時不再疊加節奏原因 |
| 視角凍結 | 架機檢核放行瞬間的 φ 用於整組的 `can_diagnose`；即時 φ 只用於 UI 提示 |
| 錄檔對齊 | `tier1.npz` 第 i 列 ↔ `video.mp4` 第 `video_idx[i]` 幀（−1 = 該幀未寫入影片）。**跨檔對齊一律用整數索引，不用浮點時間戳** |
| 棒式計時（W3） | total = 在姿勢中且已開始（HOLD 或 BROKEN）的時間；effective = HOLD 且 `body_line_deg` 在合格帶內的時間；未確認的短暫偏離不計入 effective、也不算中斷 |
| 偵測時間（W3） | `t_onset` = 第一個超標幀；`t_confirm` = 超標持續滿 `confirm_ms` 的那一幀；之後 `cooldown_s` 內同一偵測器不再發出 |
| `support_incline_deg`（W3） | 腳的支點 → 手的支點連線的仰角；手比腳高為正；手腳都在地上 ≈ 0。**知識庫的「手撐高 12–35°」指這個量**，不是 `incline_deg`（標準伏地挺身頂端 `incline_deg` 約 20°） |
