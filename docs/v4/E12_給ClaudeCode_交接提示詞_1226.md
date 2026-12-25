# E12 · 給本地 Claude Code 的交接提示詞（2026-12-26）

> 用法：先照 §1 套用修正包，再把 §2 整段貼給 Claude Code。§3、§4 是後續兩輪，等前一輪實測過再貼。

---

## 1. 先套用修正包（您自己做，約 5 分鐘）

確認 Claude Code 沒有在改檔、伺服器已關閉，然後在專案資料夾執行：

```powershell
git status                                   # 除了 docs/temp.txt，不應有其他改動
git switch v4
git am (Get-ChildItem "$HOME\Downloads\coach_fixpack_1226\*.patch" | Sort-Object Name | ForEach-Object FullName)
uv run python -m pytest tests/test_subject_lock.py tests/test_review_clip.py -q
git tag v4-cp9
git push origin v4 --tags
```

- `git am` 會依序產生 3 個 commit，不用再 commit。
- 失敗就執行 `git am --abort`，會完全恢復原狀，再把錯誤貼給我。
- 修正包以 `b1264a0` 為基礎。

## 2. 第一輪提示詞（必修，直接貼）

```
請先讀 CLAUDE.md、docs/v4/E00 最上方的「12/26 現況」、docs/v4/E09、docs/v4/E10。

【背景】我在 12/26 凌晨用真鏡頭實測了 cp4～cp8，結果與原因在 E09。明天 12/27 週日 Demo。今天的功能截止時間是 16:00，之後只修 bug。

【已經改好、不用重做】三個 commit，tag v4-cp9：
1. fix(tracking)：骨架整組消失的 bug。改了 subject_lock.py、tier1/base.py、mediapipe_backend.py、core/config.py、config/defaults.yaml、app/session.py（nothing_counted）、engine_service.py、live.py、tests/test_subject_lock.py。
2. feat(tools)：新增 tools/review_clip.py 與 tests/test_review_clip.py，把錄檔變成有標註的影片、總表和 report.md。
3. docs：新增 E09（實測結果）、E10（今天的設計）、E11（Demo 後的規劃，今天不做）、E12（本檔）。修改 E00、E02、E03、E06、B06、B07、B09、V-rec 清單、CLAUDE.md。

【這一輪依序做，每項一個 commit 與 tag，從 v4-cp10 開始】
A. PX1（E10 §5）：自動菜單排除抬腿、側棒式、波比跳。這是 Demo 的必修項。
B. BO1（E10 §4）：Boss 連戰、可選難度、連擊跨 Boss 累計。
C. SK1（E10 §3）：即時頁的「管理員：跳過檢查」與「重新鎖定我」。
D. K1（E10 §6）：結算頁的 AI 區塊全部改成雙語，中文模式輸出中文。
E. ST1 文字部分（E10 §1.2 的 1～3、§1.3 的文字）與 ST2（E10 §2）。先放文字，準備姿勢的圖有時間再做；jj_step 的圖必須修好，pl_side 的錯圖必須拿掉或重畫。
F. BG1、BG2（E10 §6）。

【限制】
- 不要調任何計數門檻，不要放寬 0.5 的可見度。
- 不要改 sim/rig.py 的既有關節座標，golden 測試必須不變。
- 不要開始 E11 的任何項目。
- docs/temp.txt 不要 commit，不要 push。
- 文件與程式不一致時，以程式為準，告訴我並改文件。

A 到 F 可以連續做，不用等我。每項都跑全套測試與 ruff（src tests tools）。全部完成後，用繁體中文一次列出我要在真鏡頭測的項目，每項寫「做什麼、應該看到什麼」。如果 13:00 前做不完，先停在完成的那一項，告訴我剩下什麼。
```

> **以下 §3、§4 已作廢（12/26 04:30）**，請改用 **E17**。保留只為了對照。

## 3. 第二輪提示詞（第一輪實測通過後）

```
第一輪實測通過。接著依序做，每項一個 commit 與 tag：
1. W2 最小版：首頁 QR code（網址含 token）、tools/tunnel.ps1（UTF-8 with BOM）。QR 在本機產生（可加純 Python 的 segno，要跑 uv lock 並告訴我），不要呼叫外部網站，因為網址裡有 token。通過後把 features.phone_camera 改成預設開啟。
2. L2＋L3（E03）：/coach-chat。選卡必須套用 web.plan_exclude。沒有 Ollama 時整個流程仍要能完成。
3. A3：整場摘要。
4. G1：無效下的骨架精華重播。只有在 1～3 都通過、而且還沒到 14:30 時才開始。
16:00 停止新功能：沒做完或沒通過測試的，用 features.* 關掉，不要留半成品在畫面上。
```

## 4. 第三輪提示詞（16:00 之後，只做文件與修 bug）

```
功能凍結。只修我回報的 bug，並完成：
1. R1 docs/ARCHITECTURE_TOUR.md（英文，以 B04 為底，含 v4 新模組）。
2. R2 docs/CHANGE_DRILLS.md：10 題，每題寫「評審可能怎麼說、改哪個檔哪一行、怎麼證明、預計幾分鐘」。至少包含：battle.hp_base、深蹲 bottom_enter、web.plan_exclude、ui.explain_card_s、目標分類表的一個選項、perception.tier1.relock_after_s。每一題你都要實際改一次、跑過證明的指令、再還原，確認寫的步驟真的可行。
3. R3：README、CHANGELOG、START_HERE、B06、B07 依實際完成的功能更新。語音句數與測試數用實際數字。沒有做完的功能不可以寫成已完成。
```

## 5. 修正包動到的檔案

| 類型 | 檔案 |
|---|---|
| 新增 | `tools/review_clip.py`、`tests/test_review_clip.py`、`docs/v4/E09…`、`E10…`、`E11…`、`E12…` |
| 程式修改 | `perception/tier1/{subject_lock,base,mediapipe_backend}.py`、`core/config.py`、`app/{session,engine_service,live}.py`、`config/defaults.yaml`、`tests/test_subject_lock.py`、`CHANGELOG.md` |
| 文件修改 | `CLAUDE.md`、`docs/v4/{E00,E02,E03,E06}`、`docs/handoff/B_交接/{B06,B07,B09}`、`docs/validation/V-rec_錄製清單.md` |
