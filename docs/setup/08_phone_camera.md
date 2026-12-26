# 用手機當鏡頭（iPhone／Android）

手機只負責看：在手機上找出骨架，**只傳骨架座標**，影像不離開手機。計數、語音、錄檔都在筆電。
畫面與計數比筆電鏡頭慢一點（多一段網路），要精準示範時請用筆電鏡頭。

## 第一次準備

1. 安裝 PowerShell 7：`winget install Microsoft.PowerShell`
2. 安裝 cloudflared：`winget install Cloudflare.cloudflared`，裝完重新開一個 PowerShell 7 視窗。
3. 下載姿勢模型（已經下載過就跳過）：`uv run python tools/fetch_models.py`

## 每次使用

1. 第一個視窗啟動伺服器：

   ```powershell
   uv run python -m coach.web --set features.phone_camera=true features.phone_qr=true
   ```

2. 第二個視窗開 Tunnel，這個視窗要一直開著：

   ```powershell
   pwsh tools/tunnel.ps1
   ```

   伺服器不是用 8765 時加上 `-Port <埠號>`。

3. 首頁會自動出現 QR code。用手機的相機掃描，開啟連結，按「開啟鏡頭」並允許相機。
4. 手機橫放、架穩，全身都要入鏡。
5. 回到筆電選動作，按「用手機鏡頭開始」。
6. 結束後在第二個視窗按 `Ctrl+C`，Tunnel 就會關閉。

## 安全

- 從外面只能打開手機鏡頭頁和它需要的檔案；首頁、歷史紀錄、結算、設定從外面打開都是 403。
- 手機頁要有通行碼。通行碼每次啟動都不同，只放在 QR code 裡，不會印在視窗或寫進紀錄檔。請不要把 QR code 拍照分享。
- QR code 在筆電上產生，不會送到外部網站。
- 懷疑通行碼外流時，關掉伺服器再重新啟動，舊的 QR code 就失效了。

## 出問題時

| 現象 | 處理 |
|---|---|
| `找不到 cloudflared` | 裝完後要重新開 PowerShell 視窗 |
| `連不到 http://127.0.0.1:8765/api/phone` | 伺服器還沒開、埠號不同，或啟動時沒有加 `features.phone_qr=true` |
| 一直沒有拿到網址 | 學校或公司的網路可能擋掉 Cloudflare。改用手機熱點，或用筆電鏡頭 |
| 有 `~/.cloudflared/config.yml` | Quick Tunnel 不能和它一起用。先把那個檔案改名 |
| 手機顯示「連結無效或已過期」 | 伺服器重新啟動過。重新掃 QR code |
| 手機打開是 Cloudflare 的錯誤頁 | 剛開好的網址要等幾秒；或第二個視窗已經關掉了 |
| 手機說無法開啟鏡頭 | 到手機的瀏覽器設定允許相機；從聊天軟體裡面打開時，改用 Safari 或 Chrome |
| 右下角 fps 很低 | 關掉省電模式；網址後面加 `&model=lite` 用小模型 |

沒有網路的場地不能用 Tunnel，請直接用筆電鏡頭。
