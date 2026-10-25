# 功能旗標登記（01 §10.5）

> 規則：沒有旗標的功能不准進 main；每個旗標記錄建立日與預定移除時機。第 9 週凍結前清一次。

| 旗標（config 路徑） | 預設 | 建立 | 用途 | 預定處置 |
|---|---|---|---|---|
| `perception.tier2.enabled` | false | W1 | 診斷層總開關 | 永久（laptop_demo 需要關） |
| `filtering.one_euro.enabled` | true | W1 | 消融 1 | 永久（消融用） |
| `filtering.l0_branch.enabled` | true | W1 | L0 延遲支線 | W4 有消費者後評估 |
| `geometry.mirror_display` | true | W1 | 顯示鏡像 | 永久 |
| `ui.show_raw` | false | W1 | 濾波前後疊圖 | W9 後移除或併入 debug 模式 |
| `perception.tier1.num_poses` | **1**（W3 起） | W2 | 2 = 偵測背景有人 + 鎖定主角；您確認背景無人 → 1 | Demo 現場背景會有人時改 2（先用 `tools/bench_infer.py` 量代價） |
| `source.camera.index` / `api` / `prefer_external` | auto / auto / false | W1 修正 | 內建鏡頭與 USB 自動備援 | 永久 |
| `setup.enabled` | true | W2 | 架機檢核（`--no-setup-check` 關閉） | 永久（除錯時關） |
| `recording.enabled` | true | W2 | 每次跑都錄（`--no-record` 關閉） | 永久；`replay` profile 預設關 |
| `recording.save_video` | true | W2 | 錄 `video.mp4` | 永久（只要骨架時可關，省磁碟） |
| `recording.ask_rir` | true | W2 | 結束時在終端機詢問 RIR | 永久 |
| `audio.enabled` | true | W3 | 反射軌語音（`--no-audio` 關：不出聲但事件照記） | 永久 |
| `audio.backend` | sounddevice | W3 | `null` = 不碰音效卡（headless 自動使用） | 永久 |
| `ui.flash_on_cue` | false | W3 | L0 提示時畫面閃白框（`--flash`；T3.6 高速攝影） | W9 量完最終延遲後保留為除錯旗標 |
| `engine.detectors.<CODE>.enabled` | PL_SAG: true | W3 | 每個偵測器可單獨關（消融、Demo 對照組） | 永久 |
| `engine.fsm.<ex>.posture_feature` | pushup: incline_deg | W3 | 姿勢閘門：身體不水平時不計數 | 永久 |
