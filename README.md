# 🪞 MagicMirrorRobot

AI-powered Magic Mirror Robot Assistant built with Python, FastAPI, computer vision, voice interaction, weather, market data, and real-time news.

## 🌐 Live Demo

🚀 **[Open Magic Mirror Robot](https://magicmirrorrobot.onrender.com)**

> Hosted on Render Free. The service may take a short time to wake up after being idle.

## 專案介紹

Magic Mirror Robot Assistant 是一個外接式 AI 魔鏡機器人助理的第一階段 MVP。預設由瀏覽器 WebRTC 取得攝影機，將記憶體中的 JPEG 畫面交給 FastAPI 與 OpenCV Haar Cascade 偵測人臉，並提供全螢幕魔鏡介面。

第一版刻意只完成可靠的 Camera 與 Face Detection 基礎，尚未辨識使用者身分，也不會假裝已有 AI、語音或人臉辨識功能。

## 目前功能

- 預設使用 Chrome 的 getUserMedia() 攝影機管道，適用於 Google Meet 可用但 OpenCV 無法直接開啟的 Intel 相機。
- 瀏覽器畫面僅在記憶體中解碼、偵測，不會寫入磁碟。
- 可透過設定切換回 OpenCV 的 CameraManager 背景擷取模式。
- OpenCV Haar Cascade 支援多人臉框選與臉部數量。
- GET /health 回傳服務健康狀態。
- GET /api/status 回傳攝影機、人臉與保留給未來身分辨識的 user 欄位。
- FastAPI 直接提供黑色 Smart Mirror UI；時間每秒更新，系統狀態每秒向 API 更新。
- SQLite 啟動時自動建立 data/magic_mirror.db 與 users、tasks 資料表。
- 可獨立執行 camera_test.py 與 face_detection_test.py。
- 攝影機不可用時，後端與 UI 仍可啟動並顯示 CAMERA OFFLINE。

## 系統架構

    Browser WebRTC Camera
      ↓
    POST /api/camera/frame
      ↓
    FaceDetector (OpenCV Haar Cascade)
      ↓
    FastAPI /api/status
      ↓
    Magic Mirror UI (HTML, CSS, JavaScript)

## 安裝

需要 Python 3.11 以上。建議使用專案內的虛擬環境，避免污染全域 Python。

Windows PowerShell：

    cd MagicMirrorRobot
    .\scripts\setup_windows.ps1

若 PowerShell 的執行原則阻擋本機腳本，可在目前 PowerShell 視窗執行一次：

    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

然後再次執行 setup_windows.ps1。

macOS：

    cd MagicMirrorRobot
    bash scripts/setup_macos.sh

Linux：

    cd MagicMirrorRobot
    bash scripts/setup_linux.sh

手動建立虛擬環境也可以：

    python -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt

在 macOS 或 Linux，最後一行改為：

    .venv/bin/python -m pip install -r requirements.txt

## 啟動

Windows：

    .venv\Scripts\python.exe start.py

macOS 或 Linux：

    .venv/bin/python start.py

啟動程式會檢查 Python、依賴、OpenCV 與攝影機，接著嘗試開啟瀏覽器。Magic Mirror UI 預設位址為：

    http://127.0.0.1:8000

也可以直接執行：

    .venv\Scripts\python.exe main.py

## Dashboard 資料模組

首頁保留熊熊、相機、語音、待辦與對話儀表板，並在最上方加入三個獨立載入的資訊區塊：

- 即時新聞：中央社 CNA RSS，僅顯示標題、分類與原始連結；游標停留在跑馬燈上會暫停。
- 全球市場：TAIEX、台指期近月 TX、S&P 500、NASDAQ、Dow Jones 與 SOX。一般指數優先使用 Yahoo Finance / yfinance 的 1m、2m、5m 資料，沒有當日盤中資料才退回最近交易日日線。TX 會先嘗試 Yahoo，失敗時改用 TAIFEX OpenAPI，絕不以 TAIEX 取代 TX。
- 六都天氣：台北、新北、桃園、台中、台南、高雄，使用 Open-Meteo 的目前天氣與當日預報。

資料區塊各自快取並各自失敗，不會阻塞原本的相機、語音與熊熊互動。畫面會明確標示「最新可取得資料」或「資料更新延遲」，不會把最近交易日偽裝成即時行情。這三項資料來源不需要把 API 金鑰放到前端；`.env` 中的 `CWA_API_KEY` 與 `NEWS_API_KEY` 僅保留給未來替換資料來源時使用。

新增 API：

    GET /api/markets
    GET /api/weather
    GET /api/news
    GET /api/health

## API

健康檢查：

    GET /health

回應：

    {"status": "ok"}

即時狀態：

    GET /api/status

範例回應：

    {
      "camera": true,
      "face_detected": true,
      "face_count": 1,
      "user": null,
      "camera_index": 0,
      "error": null
    }

user 在第一階段永遠是 null，因為尚未進行人臉身分辨識。

## Browser Camera Mode（預設）

開啟 `http://127.0.0.1:8000` 後，在 Chrome 的權限提示選擇 **Allow**。取得第一張畫面後，右上角會變成 `CAMERA ONLINE`，並每約 0.9 秒更新人臉偵測結果。

這個模式使用與 Google Meet 相同的瀏覽器相機存取途徑。若顯示相機正在使用中，請先關閉 Google Meet、Teams 與 Windows 相機，再按頁面右上角的 **Enable camera**。

若要改回舊的 OpenCV 數字索引掃描方式，在 `.env` 加入：

    MAGIC_MIRROR_CAMERA_SOURCE=opencv

## 免費多人測試分享（HTTPS）

本專案可用 Cloudflare Quick Tunnel 建立免費的暫時 HTTPS 分享網址。它不需要帳號、網域或開啟路由器連接埠；受邀者直接用網址開啟後，在**自己的瀏覽器**允許相機與麥克風即可使用。

這是測試／展示用途：網址每次重新建立都會改變、沒有服務等級保證。分享版會要求 `MAGIC_MIRROR_ACCESS_CODE` 通行碼；登入後的瀏覽器會取得 12 小時有效的簽名、HttpOnly Cookie。通行碼只在 `.env`，不會寫進前端或 Git。

請將網址與通行碼分開傳給受信任的人；目前仍是**共用通行碼**而非個人帳號，所有受邀者會共用這台電腦的 SQLite 待辦與文字對話資料。不要把含私人內容的連結公開貼到社群。

先啟動魔鏡，再於另一個 PowerShell 視窗執行：

    .\scripts\start_free_share.ps1

終端機會輸出一個 `https://...trycloudflare.com` 網址。分享該網址即可；保持兩個 PowerShell 視窗開著，按 `Ctrl+C` 停止分享。這個腳本使用專案內的 `tools\cloudflared.exe`，該執行檔不會提交到 Git。

Cloudflare 官方將 Quick Tunnel 定位為開發／測試工具，並限制同時處理中的請求數量；若之後需要固定網址、帳號分流與長期使用，請改用具登入保護的正式部署。

## Camera Test

Windows：

    .venv\Scripts\python.exe camera_test.py

顯示預覽視窗後，按 q 關閉。若沒有攝影機或存取權限，程式會輸出原因並正常結束。

## Camera Scan 與手動選擇

先執行完整硬體掃描。Windows 會測試 index 0–5 的 DSHOW、MSMF 與 ANY backend，且每一次測試後都會釋放裝置：

    .venv\Scripts\python.exe scripts\camera_scan.py

如果掃描結果顯示可用攝影機，可將 .env.example 複製成 .env，指定該組合：

    CAMERA_INDEX=0
    CAMERA_BACKEND=DSHOW

預設均為 auto。CameraManager 在攝影機離線或 USB 裝置重新插入後，會每約 5 秒重新掃描；後端與 UI 不會因此停止。

## Face Detection Test

Windows：

    .venv\Scripts\python.exe face_detection_test.py

程式會開啟攝影機、框選所有人臉，並在終端機輸出 Faces detected: N。按 q 關閉。

## 常見問題

### 顯示 CAMERA OFFLINE

請確認沒有其他程式正在佔用攝影機，例如 Teams、Zoom 或 Windows Camera。也請在 Windows 設定的 隱私權與安全性 → 相機 中，開啟桌面應用程式的相機存取權。

### OpenCV 無法 import

確認使用的是專案虛擬環境，然後重新安裝依賴：

    .venv\Scripts\python.exe -m pip install --upgrade pip
    .venv\Scripts\python.exe -m pip install --force-reinstall -r requirements.txt

不要同時安裝 opencv-python 和 opencv-python-headless，否則 GUI 預覽可能發生衝突。

### Port 8000 已被占用

結束佔用連接埠的程式，或設定另一個連接埠後重新啟動。

Windows PowerShell：

    $env:MAGIC_MIRROR_PORT = "8001"
    .venv\Scripts\python.exe start.py

### Haar Cascade 缺失

FaceDetector 初始化時會指出檔案位置。重新安裝 opencv-python 通常即可修復。

## Windows

建議使用 Python 官方 Windows 安裝程式，安裝時勾選 Add Python to PATH。若有多個 Python 版本，setup_windows.ps1 會優先使用 Python Launcher。

## macOS

請確認 Terminal 可以找到 python3。攝影機第一次使用時，macOS 會詢問 Terminal 或 Python 的相機權限，請允許。

## Linux

請確保目前帳號擁有攝影機裝置存取權。部分發行版需要將帳號加入 video 群組後重新登入。

## 未來 Roadmap

- Phase 1：Camera + Face Detection（目前完成）
- Phase 2：Face Recognition
- Phase 3：SQLite User Profile
- Phase 4：Speech-to-Text
- Phase 5：AI Assistant
- Phase 6：Text-to-Speech
- Phase 7：Weather + Calendar + Todo
- Phase 8：Jetson deployment
- Phase 9：ESP32 + Servo
- Phase 10：Smart Mirror Hardware

## 安全性

API key 不會寫入程式碼。未來服務需要的設定請放入 .env；可由 .env.example 複製後填入。data/、.env 和 .venv/ 已列入 Git 忽略規則。
