# B05 · 分支、commit、PR，以及遺失的工作

> 2026-12-24 從 GitHub 實際讀取（匿名 clone ＋ `git fetch origin refs/pull/{1,2}/head`）。

---

## 1. GitHub 上的分支

| 分支 | HEAD | 內容 |
|---|---|---|
| `main` | `6e7bf30`（10/25） | W0–W3（v0.3.0）＋ README |
| `v1` | `3608244`（11/23） | W0–W3 → pack-a（`f6b754f`）→ pack-c（`3608244`）。**沒有** pack-a.1、pack-b 的獨立 commit（內容已併進）、**沒有階段 1–2** |
| `V2` | `f017eb5`（12/22） | `v1` ＋ 3 個 commit（朋友） |
| `V3` | `66f2350`（12/23） | `V2` ＋ 6 個 commit（朋友） |

## 2. PR

| PR | head | 內容 | 狀態（12/24 讀取時） |
|---|---|---|---|
| #1 | `V2`（`f017eb5`） | 新動作、主角鎖定、保持不動、Windows 打包 | 未合併 |
| #2 | `V3`（`66f2350`） | 桌面 V3、Boss 戰、insights、本機 AI、週計畫 | 未合併 |

（base 分支名稱無法從這個環境的 API 讀到；從 commit 圖看，V3 線性包含 V2。）

### V3 的 commit 細節

| commit | 訊息 | 檔案數 |
|---|---|---|
| `5cbb14c` | V3 - Desktop app, AI coaching, boss battle and improved tracking | 47（+1946/−152） |
| `98927c9` | V3.1: AI coaching, automatic regeneration and stability fixes | 28 |
| `abd9543` | Fix recording import formatting for CI | 1 |
| `c51bd67` | Release V3.1 with updated Windows installer and CI fixes | 2（**安裝檔最後一次更新**） |
| `9d7b815` | V3.2: Add local AI workout planner | 11（+680） |
| `66f2350` | Fix V3.2 planner localization and CI | 4 |

## 3. ⚠ 遺失的工作：「階段 1–2」

11/23 Claude 交付的程式碼包，當時本地 commit `da8cfc5`（基於 README commit `7e61281`），**使用者沒有推上 GitHub；Claude 的工作環境之後被重置，patch 與 zip 都不在了**。（11/23 交付給使用者的檔案如果還在使用者電腦的下載資料夾，可能還找得到：`stage12/` 底下的 `*.patch`、`*.zip`。）

它包含（依當時的實作歷程）：

| 項目 | 內容 | V3 是否已有替代 |
|---|---|---|
| setup 語音 `engine/setup_voice.py` | 架機某格紅超過 2 秒，依優先序說一句（「請往後退一步」）；同句至少隔 6 秒 | ✗ 無 |
| 通過後凍結距離與水平 | 站著通過後趴下，不再被「距離」擋（解決 K1 量不到） | ✗ 無 |
| 兩段式深蹲轉身只看兩格＋15 秒逾時＋「好，開始」 | | 🔄 V3 預設不轉身 |
| 距離檢核改用像素/短邊 | 修「俯臥誤報太遠」 | ✗ 無（**V3 是否仍有此問題要實測**） |
| 保持不動改速度、光線加 `noisy_keypoints` | | 🔄 V2 用另一種演算法解決 |
| CameraHub 鏡頭常駐、閒置預覽 | 切頁不重開鏡頭 | ✗ 無 |
| 首頁「下一步」面板、安全確認（F11）、首次引導、快照按鈕 | | ✗ 無（V3 首頁有 AI 設定卡） |
| 新卡 `pu_decline`、`sq_narrow`、`pl_leglift`（非 MVP） | | ✗ 無（V2 加了另外 9 張） |
| `pl_side` 人偶視角、decline 地板修正 | | ✗ |
| **PL_SAG 不吃覆寫的 bug** | | ✅ **已重做成修正包**（C 資料夾） |
| cue 縮短、10 條新 setup cue、`cue_pu_flare` 改「手肘收回來」 | | ✗ |
| 工具：`mvp_session.py`、`report_bundle.py`、`demo_check.py`、`web_smoke.py`、`cue_length.py` | | ✗（`tools/` 沒有這些） |
| `pytest -m slow` 標記（快速測試 ~13 秒） | | ✗ |
| 文件：`runbook_v1_stage1_2.md`、`devlog/v1_stage1_2.md` | | ✗（使用者有的中文版在 uploads） |

**建議**：不要嘗試整包復原（會跟 V2 的 setup_check 大幅衝突）。Demo 後依需要**逐項在 V3 上重做**；優先序：俯臥距離（先實測）→ setup 語音 → 通過後凍結距離/水平 → `demo_check.py`。

## 4. 本地工作的建議流程（使用者）

```powershell
cd D:\Projects\coach          # 以實際資料夾為準
git fetch origin
git switch V3                  # 第一次：git switch -c V3 origin/V3
git status                     # 確認乾淨
git am C:\Downloads\0001-fix-PL_SAG-honour-the-card-s-signal-override-pl_knee.patch
uv sync --locked
uv run python -m pytest -m "not camera and not model"
git push origin V3             # 推上去後 PR #2 會自動更新
```

`git am` 失敗時：`git am --abort`，改用 `git apply --3way <patch>`，再自己 commit。

## 5. 給新對話 Claude：怎麼讀這個 repo

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone --no-single-branch --depth 50 https://github.com/JoeyHuang329/i2p_final_project repo
cd repo
git fetch --depth 200 origin '+refs/pull/1/head:refs/remotes/pr/1' '+refs/pull/2/head:refs/remotes/pr/2'
git worktree add ../v3 origin/V3
cd ../v3 && uv sync && uv run pytest -p no:cacheprovider     # 約 3–4 分鐘，615 passed（套修正包後 616）
```
- `GIT_LFS_SKIP_SMUDGE=1`：避免拉 150 MB 安裝檔。
- 在這種 session 裡 `gh pr view`（GraphQL）會被擋、REST API 對未附加的 repo 也會 403；用上面的 git refs 就能讀 PR 內容。
- 多個 worktree 共用一個 `.venv` 時，editable install 會指向第一個 worktree 的 `src`；跑其他 worktree 的測試要加 `PYTHONPATH=<該 worktree>/src`。

## 6. v4 之後（12/24 起）

- 新分支 **`v4`** 從 `origin/V3` 開出，第一個 commit 是 PL_SAG 修正，第二個是 `CLAUDE.md`＋`docs/v4/`＋`docs/handoff/`（tag `v4-cp0`）。
- Claude Code 每完成一個任務 commit＋`git tag v4-cpN`；使用者 `git push origin v4 --tags`。
- 退回：`git reset --hard v4-cp<N>`。
- 具體步驟見 B12 §1。

## 7. PR 的 base（12/24 03:00 由使用者截圖確認）

- **PR #2：`V3` → `main`**，11 個 commit（含 pack-a、pack-c、V2、V3），304 個檔案變更。
- `main`（`6e7bf30`）不是 V3 的祖先：兩者只在 `README.md` 衝突（main 那一行隱私說明 V3 已經包含）。
- 處理方式：v4 建立時先 `git merge origin/main -X ours`；凍結後開 `v4` → `main` 的 PR 合併，再關閉 #1、#2（B12 §4）。
