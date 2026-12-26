# E10 · 準備姿勢示意、管理員跳過、Boss 改版與菜單修正

> 來源：使用者 12/26 的兩項需求與實測問題（E09）。對象：Claude Code。
> 順序：§5 → §4 → §3 → §1、§2 → §6。每節一個 commit 與 tag。

---

## 1. ST1：準備姿勢

> **已完成（v4-cp14）**，含準備姿勢的圖；§1.2 第 5 項（圖上的小相機圖示）沒做，卡片頁已有鏡頭擺位圖。深蹲勾選「加測站距」時要先面向鏡頭，所以即時頁在轉身前改說「先面對鏡頭量站距」。

### 1.1 使用者的問題與答案

> 「棒式的時候，人應不應該一開始就直接撐？」

**按開始之後才就位。** 流程是：按開始 → 走到位置擺好準備姿勢 → 架機檢查連續通過 1 秒 → 開始計數或計時。架機檢查**沒有時間限制**，可以慢慢來；棒式先跪著準備，撐起來後約 1.6 秒開始計時，不用提早硬撐。

### 1.2 要做的

1. **卡片頁**：示範動畫旁加「準備姿勢」靜態圖與一句話，標題「① 先這樣準備」「② 再這樣動」。
2. **即時頁**：狀態是 `setup` 時顯示同一張圖和文字，進入計數就收起。這是最重要的一處，因為使用者就是在這時不知道要做什麼。手機 `/cam` 也顯示文字（圖可省略）。
3. **休息頁**：預告下一項時顯示它的準備姿勢，利用休息時間先就位。
4. 圖用 `build/mannequin.py` 的第 0 幀產生 `generated/mannequin/<id>_ready.png`。`pl_*` 例外：畫**跪姿、前臂著地**的準備姿勢，不要直接畫撐起。做不出來就先放文字，不要放錯的圖。
5. 圖上加一個小相機圖示，標明鏡頭在哪一側（資料用 `spec.view`）。
6. 文字放 `i18n/{zh_TW,en}.yaml` 的 `ready.<卡片 id>`；加測試：22 張卡中英都有。

### 1.3 文字（直接使用）

| 卡 | zh_TW | en |
|---|---|---|
| `sq_chair` | 側對鏡頭，站在椅子前，雙腳與肩同寬，膝蓋打直。 | Side-on to the camera, stand in front of the chair, feet shoulder-width, knees straight. |
| `sq_std` | 側對鏡頭站直，雙腳與肩同寬，膝蓋打直。 | Side-on to the camera, stand tall, feet shoulder-width, knees straight. |
| `sq_wide` | 側對鏡頭站直，雙腳約一倍半肩寬，腳尖朝外。 | Side-on to the camera, stand tall, feet about 1.5 shoulder-widths apart, toes out. |
| `sq_split` | 側對鏡頭，一腳在前、一腳在後，上身站直。 | Side-on to the camera, one foot forward, one foot back, torso upright. |
| `pu_wall` | 側對鏡頭，面向牆站，離牆約一步半。雙手撐牆與肩同高，手臂打直，身體微微前傾。 | Side-on to the camera, face the wall about 1.5 steps away. Hands on the wall at shoulder height, arms straight, body leaning slightly. |
| `pu_incline` | 側對鏡頭，雙手撐在穩固的椅面上，手臂打直，身體從頭到腳一直線。 | Side-on to the camera, hands on a stable chair, arms straight, body in one line. |
| `pu_knee` | 側對鏡頭，雙膝著地，雙手撐地，手臂打直，從頭到膝一直線。 | Side-on to the camera, knees and hands on the floor, arms straight, one line from head to knees. |
| `pu_std` | 側對鏡頭，雙手撐地略寬於肩，手臂打直，從頭到腳跟一直線。 | Side-on to the camera, hands slightly wider than shoulders, arms straight, one line from head to heels. |
| `pu_narrow` | 鏡頭在您的斜側面。雙手撐在胸口下方，比肩窄，手臂打直。 | Camera diagonally to your side. Hands under your chest, narrower than shoulders, arms straight. |
| `pl_knee` | 側對鏡頭，先跪著，前臂放在肩膀正下方。準備好再把臀部放低成一直線。 | Side-on to the camera, kneel with forearms under your shoulders. When ready, lower your hips into one line. |
| `pl_std` | 側對鏡頭，先跪著，前臂放在肩膀正下方。準備好再伸直雙腿撐起來，約兩秒後開始計時。 | Side-on to the camera, kneel with forearms under your shoulders. When ready, straighten your legs; timing starts about two seconds later. |
| `pl_side` | 面向鏡頭側躺，下方手肘在肩膀正下方。準備好再抬起臀部。 | Face the camera, lie on your side with your elbow under your shoulder. When ready, lift your hips. |
| `pl_long` | 側對鏡頭，先跪著，前臂放在額頭前方。準備好再伸直雙腿撐起來。 | Side-on to the camera, kneel with forearms ahead of your forehead. When ready, straighten your legs. |
| `lr_double` | 側對鏡頭仰躺，雙腿伸直貼地，雙手放身旁。 | Side-on to the camera, lie on your back, legs straight on the floor, arms by your sides. |
| `lr_single` | 鏡頭在側面偏頭的方向。仰躺，雙腿伸直貼地。 | Camera to your side, slightly towards your head. Lie on your back, both legs straight on the floor. |
| `lr_bent` | 側對鏡頭仰躺，膝蓋彎曲，腳放在離臀部遠一點的地上。 | Side-on to the camera, lie on your back, knees bent, feet on the floor well away from your hips. |
| `jj_std` | 面向鏡頭站直，雙腳併攏，雙手放身旁。 | Face the camera, feet together, arms by your sides. |
| `jj_step` | 面向鏡頭站直，雙腳併攏，雙手放身旁。等一下腳是**往旁邊**踏，不是往前抬。 | Face the camera, feet together, arms by your sides. You will step out to the **side**, not lift your leg forward. |
| `jj_cross` | 面向鏡頭，雙腳交叉站，雙手在胸前交叉。 | Face the camera, ankles crossed, arms crossed in front of your chest. |
| `bu_no_jump` | 側對鏡頭站直，前方留出趴下的空間。 | Side-on to the camera, stand tall, leave room in front to get down. |
| `bu_std` | 側對鏡頭站直，前方留出趴下的空間，確認頭上沒有燈。 | Side-on to the camera, stand tall, leave room in front, check there is no lamp above you. |
| `bu_pushup` | 側對鏡頭站直，前方留出趴下的空間，確認頭上沒有燈。 | Side-on to the camera, stand tall, leave room in front, check there is no lamp above you. |

表中的 `**` 只是強調，寫進 YAML 時拿掉。

## 2. ST2：修正錯誤的示意圖

> **已完成（v4-cp14）**。`pl_side` 改成在 `build/mannequin.py` 直接畫（不加 rig 模板）。另外修了表上沒列的兩張錯圖：`pl_knee` 原本腳尖撐地、`pl_long` 原本和標準棒式相同。

| 卡 | 問題 | 改法 |
|---|---|---|
| `jj_step` | 踏出的腳是淡灰色，而且懸空 | 正面動作（`jack`）左右腿**同色**；最低的腳踝對齊地面，支撐腿微彎或骨盆略降；頂點畫一個**往外的箭頭** |
| `jj_std`、`jj_cross` | 左側手腳淡灰 | 同上，左右同色 |
| `pl_side` | 畫成一般棒式 | rig 沒有側棒式姿勢。加一個 `side` 模板；時間不夠就**拿掉這張圖**，改放文字。不可保留現在這張 |

改完重跑 `uv run python -m coach.build`（只跑人偶那一步即可），並把 22 張圖拼成一張總表讓使用者一眼看完。
注意：rig 也用來產生合成測試資料，**只改繪圖**，不要改 `_template_jack` 的關節座標，否則 golden 會變。

## 3. SK1：管理員跳過檢查

> **已實作**（12/26）。補充：跳過時斜站角度太大，膝角會被透視壓扁，可能整組判成半程（合成測試：偏側面 50° 以上正常，40° 全判半程），所以鏡頭還是要盡量放側面。`review_clip.py` 重播這種錄檔時會在同一幀跳過。手機鏡頭沒有主角鎖定，所以不顯示「重新鎖定我」。

### 3.1 行為

- 按下開始、進入即時頁後才出現；只在 `setup`、`prescribe`、`turn` 時顯示，開始計數就消失。
- 小的次要按鈕：「管理員：跳過檢查」／"Admin: skip checks"。旁邊一行小字：「跳過後，角度與次數可能不準」。
- 按一次就直接進入計數。整場課表中**每一組各按一次**，不會記住。
- 旗標 `features.admin_skip`，預設 `true`。

### 3.2 實作

1. `POST /api/skip-setup`，帶畫面上的 `session_id`，對不上就忽略（防舊分頁）。**只開放本機**；`web/access.py` 不要加這條，Tunnel 進來的一律 403。
2. 和 `_lang_req` 一樣：路由只設旗標，由引擎執行緒在下一幀 `session.step` 前處理。不要在路由裡直接改 session。
3. `SetSession.skip_setup(t, st)`：
   - 沒有骨架（`pose_raw.ok` 為 False）→ 不跳過，保留請求，畫面顯示「還看不到人，看到後會自動跳過」。
   - 有骨架 → `setup_passed_at = t`、用目前的視角凍結 `frozen`、處方旋鈕標成「未檢查」、狀態改 `counting`，發出事件 `setup_skipped`（列出當時沒過的檢查）。
4. 偵測器照視角合約走：視角不對時自動關閉。**不要為了跳過而放寬。**
5. `summary["setup_skipped"] = true`。結算頁顯示「這組跳過了架機檢查」；`validate_cards.py` 不把這種錄檔拿來評分；未來的排行榜也不收（E11）。

### 3.3 它不能解決什麼

跳過的是**架機檢查**，不是**骨架辨識**。骨架不見時按它沒有用，所以旁邊再放一個「重新鎖定我」：`SubjectLock` 加 `release()`（清掉 `last`、`pending`），由引擎執行緒呼叫，任何階段都能按。這是手動動作，計數中也允許。

### 3.4 測試

視角錯誤時跳過 → 之後正常計數；沒有骨架時按 → 等到有骨架才生效；計數中按 → 忽略；舊 `session_id` → 忽略；非本機 Host → 403；課表第二組不會自動跳過。

## 4. BO1：Boss 改版

> **已實作**（12/26）。補充：打倒時多出來的傷害不會帶到下一隻。結算頁的「再戰一次」沿用開始時選的等級。改版前的錄檔照樣能開。

### 4.1 現況與設計

現在 Lv 1–5 的血量是 60–140，全程正確只要 5–9 下就打完，之後做的都不算。改成**連戰**：

- 打倒一隻，下一隻（等級 +1）立刻出現，直到使用者停止。Lv 5 之後繼續出 Lv 5。
- **連擊跨 Boss 累計**，不會因為換 Boss 歸零；無效下才歸零。
- 例：從 Lv 2 開始連續 30 下全對 → 打倒 Lv 2、3、4、5 共 4 隻，第 5 隻剩 20 HP，**最高連擊 ×30**。

### 4.2 難度

卡片頁勾選魔王戰後出現 Lv 1–5 單選，預設為卡片難度。`/api/start` 加 `battle_level: int`，1–5 以外回 400；沒帶就用卡片難度，舊連結不會壞。

### 4.3 實作

- `Battle` 加 `stage`、`defeated: list[int]`、`total_damage`。`hits`、`best`、`combo` 都是整組累計。
- 血量係數移到 `config/defaults.yaml` 的 `battle: {hp_base: 40, hp_per_level: 20}`（可以當改碼演練題）。
- `_battle.html`、`battle.js`：血條上限會換，所以每次更新 `max` 和等級；打倒時顯示「打倒 Lv 2！下一隻 Lv 3」約 1.5 秒。
- 結算頁：打倒幾隻、最高連擊、總傷害。`coach_analysis.py` 目前寫「80 of 80 damage」，要一起改。
- `tests/test_battle.py` 的 `test_combo_and_victory` 驗證的是舊規則（勝利後凍結），要改寫，不是刪掉。
- 傷害仍然**只來自引擎判定有效的動作**。

### 4.4 不在這次做

多人、跨組保留血量、跨動作 → E11。

## 5. PX1：自動菜單排除還沒驗證的卡（最優先）

> **已實作**（12/26）。補充：「肌力 30 分鐘」與「低衝擊 30 分鐘（有經驗）」因為重複的家族被拿掉，每天剩 3 項，和 20 分鐘版相同。`planner.js` 的暫存改用新名稱，瀏覽器裡的舊計畫不會被叫回來。

- `config/defaults.yaml` 加 `web.plan_exclude: [lr_double, lr_single, lr_bent, pl_side, bu_std, bu_no_jump, bu_pushup]`。
- `workout_plan._eligible` 套用它。整個家族都被排除時，`_slots` 換成有驗證過的：`leg_raise → plank`、`burpee → jack`；同一天重複就拿掉，**不可丟出 `No available exercise card`**。
- 已存檔的 `active.json` 若含被排除的卡，首頁提示「有動作還在驗證中」，給一個重新產生的連結，不要自動刪。
- L2 的聊天選卡也要用同一份清單。
- 這些卡在動作頁仍可自由練習，加上「測試中」標籤。
- 測試：2 種程度 × 3 種時間 × 3 種目標 × 2／3 天，全部不含排除的卡，也不出錯。
- 哪張卡通過 V1，就從清單拿掉。

## 6. 小修

| 編號 | 內容 |
|---|---|
| BG1 ✅ cp15 | 開合跳的 `TIMEOUT` 文字改成「沒有收回到起始姿勢（雙腳併攏、雙手放下）」。原因碼不變 |
| BG2 ✅ cp15（門檻在 `session.trailing_s`）；交叉開合跳的起始姿勢是交叉，BG1 對它另用一句 | 自由練習按「結束這一組」時，若最後一下是結束前 3 秒內的 `LOST_TRACKING`，標記 `trailing: true`，不計入嘗試數與原因統計，逐下表格仍列出並註明「結束時離開」。`events.jsonl` 保留原樣；golden 不可變 |
| K1 | `analysis.html` 整頁英文 → i18n；中文模式下 facts、tips、AI 輸出都要是中文。注意輸出檢查用 `[.!?]$`，中文句尾是 `。`，沒改會全部退回規則版。**已完成（v4-cp13）**：文字在 `coach.*`；實測 gemma3:4b 會編數字與原因，所以另加檢查：數字必須量得到、建議必須對得上所選項目，不合格重試一次再退回規則版。`/insights`（訓練分析頁）與首頁的 AI 安裝區塊：**已完成（N12）**，文字在 `ins.*`、`insights.*`、`aisetup.*` |
