# 03 · Git 與 GitHub

> 計畫的風險表把「筆電出問題」列為**唯一無法事後補救的風險**。Git 是程式碼的備份；
> 資料（錄影）另有備份方案（§7）。兩者都要做。

## 1. 全域設定（一次）

```powershell
git config --global user.name  "Hsu Kuan-Huang"
git config --global user.email "<您 GitHub 帳號的 email 或 noreply 地址>"
git config --global init.defaultBranch main
git config --global core.longpaths true      # .venv / node_modules 類深路徑 > 260 字元
git config --global core.autocrlf false      # ★ 換行交給 repo 的 .gitattributes，不讓 Git 自作主張
git config --global pull.rebase true         # 單人專案：線性歷史比較好讀
git config --global fetch.prune true
git config --global core.editor "code --wait"   # 選用：用 VS Code 寫 commit 訊息
```

### 為什麼 `core.autocrlf false` + `.gitattributes`

`autocrlf true` 是「每台機器各自決定」，`.gitattributes` 是「repo 決定、所有機器一致」。本 repo：

| 檔案 | repo 內 | 工作區 | 理由 |
|---|---|---|---|
| 程式、YAML、Markdown | LF | LF | Colab / CI(Linux) / Windows 一致；VS Code 對 LF 沒問題 |
| `*.ps1` `*.bat` | CRLF | CRLF | Windows PowerShell 5.1 對 LF 偶有問題；且需 **UTF-8 with BOM**（中文註解） |
| `*.mp4 *.npz *.wav *.task *.png` | binary | binary | 不做換行轉換、不做文字 diff |

驗證：`git check-attr -a tools/setup/bootstrap.ps1`

## 2. SSH 金鑰與 GitHub（一次）

```powershell
ssh-keygen -t ed25519 -C "coach-laptop"              # 一路 Enter；建議設 passphrase
# 讓 Windows 的 ssh-agent 開機自動啟動（🛡 系統管理員 PowerShell）
Get-Service ssh-agent | Set-Service -StartupType Automatic ; Start-Service ssh-agent
ssh-add $HOME\.ssh\id_ed25519
Get-Content $HOME\.ssh\id_ed25519.pub | Set-Clipboard   # 貼到 GitHub → Settings → SSH keys
ssh -T git@github.com                                    # 應顯示 "Hi <帳號>!"
```

> 不想用 SSH：Git for Windows 內建 Git Credential Manager，HTTPS push 時會跳瀏覽器登入，也可以。

## 3. 建立私有 repo 並推上去（您的帳號：`JoeyHuang329/I2P_Final_Project`）

```powershell
cd D:\Projects\coach                 # 您目前的 repo 位置
git init
git add .
git status                           # ★ 確認沒有 .venv、data、*.task、*.mp4、sessions
git commit -m "W0-W2: env, tier1 pipeline, FSM, recorder, setup validator"

# 方式 A：GitHub CLI（winget install GitHub.cli；第一次 gh auth login）
gh repo create JoeyHuang329/I2P_Final_Project --private --source . --push

# 方式 B：先在網頁建立空的 private repo（不要勾 README/.gitignore/license），再
git remote add origin git@github.com:JoeyHuang329/I2P_Final_Project.git
git push -u origin main
```

**一定要 private**：未來會有受試者相關的 metadata 與 devlog 截圖。

> 資料夾名稱（`coach`）與 repo 名稱（`I2P_Final_Project`）不必相同；Python 套件名稱仍是 `coach`。
> Colab 端 clone 時資料夾會叫 `I2P_Final_Project`，notebook 已處理（見 05_colab.md）。

### 3.1 助教存取（TA 看得到）

助教以 **collaborator（Read 權限）** 加入，不要把 repo 改成 public：

```powershell
# 每位助教一次；<ta> = 助教的 GitHub 帳號
gh api -X PUT repos/JoeyHuang329/I2P_Final_Project/collaborators/<ta> -f permission=pull
gh api repos/JoeyHuang329/I2P_Final_Project/collaborators --jq ".[].login"   # 確認
```

網頁做法：repo → Settings → Collaborators → Add people → 選 **Read**。

**既然助教看得到，push 前多一道檢查**（也是好習慣）：

| 檢查 | 指令 |
|---|---|
| 沒有受試者資料 | `git ls-files | Select-String -Pattern "sessions|\.mp4|\.npz|config/users/s"` → 應無輸出（`example.yaml` 除外） |
| 沒有金鑰 | `git grep -nI -e "ghp_" -e "hf_" -e "AIza"` → 應無輸出 |
| devlog 截圖沒有他人的臉 | 人工看一眼 `docs/devlog/**.png` |
| 受試者代號而非姓名 | `meta.json` 只寫 `s01`… 對照表放 repo 外 |

## 4. 什麼進 Git、什麼不進

| 進 | 不進（`.gitignore` 已處理） |
|---|---|
| `src/ tests/ tools/ config/ docs/ notebooks/` | `.venv/`、`__pycache__/` |
| `pyproject.toml`、**`uv.lock`**、`.python-version` | `data/*`（錄影、校準、截圖） |
| `models/models.lock.json`、`models/README.md` | `models/*.task`、`*.onnx` |
| `docs/devlog/**`（文字、小 PNG、smoke JSON） | `config/users/*`（受試者校準值） |
| `config/users/example.yaml` | `.env`、`secrets/`、任何 API key |

> **不使用 Git LFS**：大檔（影片、模型）本來就不該進版控；模型用 URL + SHA-256 lock 重現，
> 錄影用 §7 的方式備份。LFS 的免費額度與 clone 速度在 W8 會變成負擔。

## 5. 分支與 commit 規範（單人版，夠用就好）

- `main` 永遠可跑（`uv run python -m pytest` 綠、`uv run python -m coach --profile synthetic --headless` 能跑）
- 一個任務一個短命分支：`w1/t1.4-body-frame` → 完成後 `git merge --ff-only` 或 squash
- Commit 訊息：`T1.4: ISB body frame + turn test`（以任務編號開頭，W10 寫報告時可直接 `git log --grep T1.4`）
- 每個週日（計畫的 devlog 時段）：`git push` + 打週標籤

```powershell
git tag -a w0-done -m "W0 acceptance passed" ; git push --tags
git tag -a w1-done -m "W1 acceptance passed" ; git push --tags
```

計畫中已預定的標籤：`v1.0-feature-freeze`（W9 週一）、`demo-final`（W9 結束）。

## 6. CI（GitHub Actions）

`.github/workflows/ci.yml` 在每次 push / PR 於 **windows-latest 與 ubuntu-latest** 上：
`uv sync --locked` → ruff → pytest（跳過 camera / model）→ CLI 冒煙（synthetic profile）。

- 不需要任何 secret；私有 repo 每月有免費分鐘數，這個流程約 2–3 分鐘/次
- 意義：把「`laptop_demo` 每週驗證」中能自動化的那一半自動化（沒有相機那一半仍需您手動）

## 7. 資料備份（Git 管不到的部分）

| 東西 | 位置 | 備份方式 |
|---|---|---|
| 錄影、校準（`D:\proj\data`） | 本機 | 每週日 `rclone sync D:\proj\data gdrive:coach/data --progress`，或外接硬碟 `robocopy D:\proj\data E:\coach_data /MIR` |
| 受試者同意書 | 紙本／PDF | 與影片分開存放 |

> 受試者影片上傳 Google Drive 前，同意書需含雲端處理條款（計畫上部 T5.6 的提醒）。W0–W1 只有您自己的影片，不受影響。

## 8. 常見問題

- `warning: in the working copy of 'x', LF will be replaced by CRLF`：表示全域 `core.autocrlf` 還是 true，照 §1 改成 false。
- `Filename too long`：`git config --global core.longpaths true`。
- 不小心 commit 了大檔：還沒 push 就 `git reset --soft HEAD~1`；已 push 就停下來先問，不要 force push 亂救。
