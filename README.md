# 🐾 Gemini Pet Desktop Client

配合 `gemini-pet-bff`（Cloudflare Workers）使用的獨立 Electron 透明桌面寵物客戶端，支援透明去背顯示、滑鼠點擊穿透、Windows 系統列隱藏圖示常駐，以及立繪與對話泡泡的即時縮放設定。

## ✨ 主要功能

- **透明置頂桌寵**：無邊框透明視窗，支援滑鼠穿透（僅立繪與對話泡泡區域可點擊／拖曳）。
- **Windows 系統列常駐（隱藏圖示）**：不佔用工作列空間（`skipTaskbar`），可從右下角系統列隱藏圖示點擊切換顯示／隱藏，或開啟右鍵選單。
- **顯示設定（Avatar / 對話泡泡縮放）**：
  - **Avatar 大小比例**：支援 `50%` ～ `200%` 自訂拉桿與預設比例按鈕（`75% 小`、`100% 預設`、`125% 大`、`150% 特大`）。
  - **對話泡泡 (`desktopChatBubble`) 大小比例**：支援 `60%` ～ `180%` 自訂拉桿與預設比例按鈕（`80% 精簡`、`100% 預設`、`120% 寬敞`、`140% 大型`）。
  - **一鍵重設設定**：隨時回復預設 `100%` 比例，調整即時生效並自動保存。
- **本地設定隔離**：連線網址與顯示設定儲存於系統 `userData`（Windows 為 `%APPDATA%\gemini-pet-desktop\pet-desktop-config.json`），不會寫入專案目錄或上傳至 GitHub。

## 🚀 快速開始

### 1. 安裝依賴項

```bash
npm install
```

### 2. 啟動桌寵

```bash
npm start
```

> 若在 Windows 開發環境中遇到 Electron 未正確下載執行檔的情況，可確認 `node_modules/electron/dist/electron.exe` 是否存在，或重新安裝 Electron 依賴。

也可以透過環境變數指定後端網址啟動：

```bash
PET_APP_URL=https://gemini-pet-bff.xxxx.workers.dev npm start
```

### 3. 首次設定與操作

- **首次啟動**：會顯示連線設定視窗，請輸入你的 Cloudflare Workers 部署網址（例如 `https://gemini-pet-bff.xxxx.workers.dev`），程式會自動補上 `?mode=desktop` 參數。
- **右鍵選單／系統列圖示**：
  - 顯示／隱藏桌寵到系統列
  - 展開／收合對話泡泡
  - **⚙️ 顯示設定（Avatar / 泡泡大小）...**
  - **🔗 更換 Cloudflare 連線網址...**
  - 重新整理／結束桌寵

## 📦 打包 Windows 安裝檔 (`.exe`)

使用 `electron-builder` 打包為 NSIS Windows 安裝程式（x64）：

```bash
npm run build:win
```

打包完成後，安裝檔會輸出至 `dist/` 目錄下（例如 `dist/Gemini Pet Setup 1.0.0.exe`），支援自訂安裝路徑及建立桌面／開始功能表捷徑。

## 📁 專案結構

```text
gemini-pet-desktop/
├── assets/          # 應用程式圖示 (icon.ico / icon.png)
├── main.js          # Electron 主程序（視窗管理、系統匣、IPC、縮放樣式注入）
├── preload.js       # ContextBridge 安全橋接 API
├── settings-ui.js   # 顯示設定視窗介面與互動邏輯
├── package.json     # 專案設定與 electron-builder 打包配置
└── .gitignore       # 排除 node_modules/、dist/、.env 等檔案
```
