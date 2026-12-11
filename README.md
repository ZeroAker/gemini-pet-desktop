# 🐾 Gemini Pet Desktop Client (`gemini-pet-desktop`)

配合 `gemini-pet-bff`（Cloudflare Workers）使用的 **Windows Electron 透明桌面寵物客戶端**，整合**本機 Python GPU Vision Sidecar**、**兩段式即時串流看畫面（Stage 1→2）**、**《魔獸世界》雙軌像素橋接（GeminiPetBridge）**、**全遊戲視覺圖鑑與自動認知學習（Stage A）**、**多遊戲訓練飛輪與動態 Few-Shot（Stage B）**、本機桌面自動化動作及 WhatsApp 通知橋接。

> 所有個人化本機設定、圖鑑、訓練範例與本地模型檔案皆隔離儲存於 repo 之外的 `Documents\GeminiPetWorkspace\`（或 OneDrive 重導向之 `文件\GeminiPetWorkspace\`）及 `%APPDATA%\gemini-pet-desktop\`，不會寫入專案目錄或上傳至 GitHub。

---

## ✨ 核心功能

### 1. 透明置頂桌寵與系統列常駐
- **無邊框透明視窗**：支援滑鼠點擊穿透（僅立繪與對話泡泡區域可點擊／拖曳），可切換「永遠置頂」或「一般視窗層級」。
- **Windows 系統列隱藏圖示常駐（`skipTaskbar`）**：支援快速切換顯示／隱藏、展開對話泡泡、調整 Avatar（`50%–200%`）與泡泡（`60%–180%`）縮放比例，以及開啟本機視覺工作台 `/debug`。
- **本機動作與 WhatsApp 橋接**：支援經授權的本機桌面工具操作（`local-actions-service.js`）與 WhatsApp 訊息提醒（`whatsapp-service.js`）。

### 2. 本機 GPU Vision Sidecar & 兩段式串流監測（`sidecar/`）
- **純 RAM 零落盤截圖 + 隱私守衛（`vision/privacy.py`）**：透過 DXCam / MSS 擷取前景畫面，自動屏蔽密碼管理器、銀行、敏感視窗與個資文字。
- **2-Stage 串流監控（`vision/stream_watcher.py`）**：
  - **Gate 1（靜態畫面跳過）**：低成本像素差值濾除靜止畫面，零 GPU 推論成本。
  - **Stage 1（低清快篩）**：支援單張 `480×270` 或 `3 幀動態條 (T-6s / T-3s / NOW)`，使用本機 Ollama VLM（如 `qwen3.5:9b`）毫秒級判定是否值得精讀。
  - **Stage 2（統一雙軌精讀管道 `vision/vision_pipeline.py`）**：命中後自動分流至 **WoW 雙軌管道** 或 **通用遊戲視覺管道**，並提供 `http://127.0.0.1:8766/debug` 五頁籤視覺工作台。

### 3. Stage A — 遊戲物件視覺認知系統
- **《魔獸世界》雙軌融合（`wow-addon/GeminiPetBridge` + `vision/wow_bridge.py` + `vision/wow_vision.py`）**：
  - 透過遊戲內插件左上角像素條即時讀取 100% 精準遙測（角色／專精／血量／資源／寵物／目標與 ToT 仇恨／隊伍人數／掉落）。
  - 緊急事件（陣亡、OT 搶仇恨、坦克甩仇恨、低血量、隊友陣亡）走 `<5ms` Zero-VLM 快速通道；場景／Boss／掉落事件則走 **Bridge 精準數據 + 720p VLM `visual_scene` 雙軌融合**。
  - 獨立 `vision/ocr_engine.py`（共用單一常駐 Windows 原生 WinRT OCR 引擎）與 `vision/wow_ocr.py`（WoW 專用 `TARGET` / `TARGET_TOT` 切分薄層）。
- **通用遊戲視覺圖鑑（`vision/game_atlas.py` + `vision/visual_embedder.py`）**：
  - 支援《異環 (NTE)》及任意自訂遊戲，採 **DINOv2-small ONNX（本機 CPU ~45ms、0 VRAM）+ 上置橢圓前景遮罩 OpenCV** 雙路融合比對，大幅消除半透明 3D 背景干擾，並支援灰階／CD 暗化頭像識別與同角色多造型（Per-Skin）去重。
  - **全自動 Stage-0 學習（1A + 2A）**：
    - 首次遇到未校準遊戲自動排程雲端框選 HUD ROI。
    - 背景每 4 秒低開銷掃描未知角色與 Boss，具備連續幀穩定度守衛、動態模糊／選單截斷過濾與每日雲端配額控制。
    - **多 Boss（1–4 隻）支援**：支援寬版 `BOSS` 槽位自動拆名（及選填 `BOSS_2..4`），單次雲端辨識即可將同場多隻 Boss 全部入庫，並支援低血量 Boss 血條偵測、斜體字空 OCR 後備與手動刪除後即時重新學習。

### 4. Stage B — 多遊戲訓練飛輪與動態 Few-Shot（`vision/game_samples.py`）
- **統一全遊戲範例庫**：整合 WoW（自動無縫遷移舊版 `wow_golden_samples/`）與所有通用遊戲範例，並透過 `vision/job_broker.py` 統一排程 Stage A（Atlas）與 Stage B（Teacher）雲端背景任務。
- **DINOv2 多樣性採樣與 Teacher 蒸餾**：自動過濾重複畫面、收集高多樣性實戰幀交由雲端 Gemini Teacher 標註（高信心自動收錄、中信心進草稿待審），並即時匯出 LLaMA-Factory / Unsloth 相容之 ShareGPT Vision `lora_dataset.jsonl`。
- **即時動態 Few-Shot 注入**：推論前以 DINOv2 檢索最相似的已驗證範例注入本地 9B VLM，未微調前即可即時提升辨識準度。

---

## 🚀 快速開始

### 1. 安裝 Electron 依賴與啟動桌寵

```bash
npm install
npm start
```

亦可透過環境變數指定後端網址：

```powershell
$env:PET_APP_URL="https://gemini-pet-bff.xxxx.workers.dev"; npm start
```

### 2. 設定本地 Python GPU Vision Sidecar（選配但強烈推薦）

```powershell
cd sidecar
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

- 確保本機已安裝並啟動 [Ollama](https://ollama.com/) 且已拉取視覺模型（預設 `qwen3.5:9b`）。
- 若要啟用本機 DINOv2-small 深度特徵比對，將 `dinov2_small.onnx` 放置於 `Documents\GeminiPetWorkspace\models\dinov2_small.onnx`。
- 桌寵啟動後可瀏覽 `http://127.0.0.1:8766/debug` 開啟 **多遊戲視覺認知 & 訓練工作台**（即時日誌、串流監控、遊戲圖鑑 Atlas、WoW Bridge & ROI 校準、Stage B 範例庫與飛輪）。

### 3. 安裝 WoW Bridge 插件（遊玩魔獸世界時）

執行 `wow-addon\install-wow-addon.ps1`（或 `.bat`）將 `GeminiPetBridge` 安裝至對應 WoW 版本的 `Interface\AddOns\`，進遊戲啟用插件即可在 `/debug` 的 WoW 頁籤驗證即時像素直連。

---

## 📦 打包 Windows 安裝檔 (`.exe`)

```bash
npm run build:win
```

打包完成後，NSIS 安裝檔會輸出至 `dist/`（例如 `dist/Gemini Pet Setup 1.0.0.exe`）。

---

## 📁 專案結構

```text
gemini-pet-desktop/
├── assets/                              # 應用程式圖示 (icon.ico / icon.png)
├── main.js                              # Electron 主程序（視窗管理、系統匣、IPC、Sidecar 輪詢與自動保活）
├── preload.js                           # ContextBridge 安全橋接 API（window.electronPet）
├── settings-ui.js                       # 顯示設定視窗介面（Avatar / 泡泡縮放）
├── screen-vision-service.js             # 前景視窗偵測、Sidecar 代理與規則檔管理
├── gpu-vision-sidecar.js                # Python GPU Sidecar 生命週期與健康檢查管理
├── local-actions-service.js             # 本機桌面自動化動作執行器（需明確授權）
├── whatsapp-service.js                  # WhatsApp 訊息橋接與通知轉發
├── wow-addon/
│   ├── GeminiPetBridge/                 # WoW 原生 Lua 像素遙測橋接插件
│   ├── install-wow-addon.ps1            # PowerShell 一鍵安裝腳本
│   └── install-wow-addon.bat
├── sidecar/                             # 本機 Python GPU Vision Sidecar（127.0.0.1:8766）
│   ├── server.py                        # HTTP API 服務入口與狀態上下文
│   ├── mcp_wow_server.py                # WoW 狀態 MCP 查詢介面
│   ├── benchmark.py                     # 本機 VLM 延遲基準測試
│   ├── requirements.txt
│   ├── config/
│   │   └── vision_settings.default.yaml # 預設視覺擷取與 VLM 設定範本
│   └── vision/
│       ├── capture.py                   # DXCam / MSS 純 RAM 畫面擷取與前景裁切
│       ├── config.py                    # YAML 設定與 App 提示規則熱重載
│       ├── privacy.py                   # 隱私視窗封鎖與敏感文字脫敏
│       ├── visual_embedder.py           # 共用視覺特徵引擎（DINOv2-small ONNX + 橢圓前景 OpenCV）
│       ├── ocr_engine.py                # 遊戲無關之共用常駐 Windows WinRT OCR 引擎
│       ├── vlm_client.py                # 通用 Ollama Vision 結構化推論客戶端
│       ├── vision_pipeline.py           # 統一雙軌精讀管道（WoW 雙軌 / 通用遊戲 Atlas+FewShot）
│       ├── stream_watcher.py            # 2-Stage 即時串流快篩與 Stage-0 背景圖鑑掃描
│       ├── game_atlas.py                # 通用遊戲視覺圖鑑、多 Boss（1–4 隻）辨識與自動學習佇列
│       ├── game_samples.py              # 統一全遊戲範例庫、Teacher 蒸餾、動態 Few-Shot 與 LoRA JSONL 匯出
│       ├── job_broker.py                # Stage A / Stage B 統一雲端背景任務排程派發器
│       ├── wow_bridge.py                # GeminiPetBridge 像素解碼與極速事件偵測
│       ├── wow_ocr.py                   # WoW 專屬 ROI OCR 薄層（TARGET / TARGET_TOT 切分）
│       ├── wow_vision.py                # WoW VLM Schema/Prompt、4K HUD 拼圖、資源條與狀態校準
│       └── debug_ui.py                  # /debug 五頁籤本地視覺認知與訓練工作台
├── package.json
└── .gitignore
```
