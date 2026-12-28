# 👁️ Gemini Pet Local GPU Screen Vision Sidecar

專為 **RTX 5090 + Electron 桌寵 + `gemini-pet-bff`** 設計嘅**私隱優先 GPU 直出畫面感知服務**：

- **GPU 直出擷取**：透過 Windows DXGI (`bettercam`) 直接由顯卡拎 4K 畫面（~3ms），唔再靠慢速 Electron `desktopCapturer`。
- **高解像度睇清細字**：預設模板 [vision_settings.default.yaml](config/vision_settings.default.yaml) 將 `proactive_max_width/height` 同 `detail_max_width/height` 設為 **`2560×1440` (1440p)** 上限（亦可按顯卡與速度於 `Documents\GeminiPetWorkspace\vision_settings.yaml` 自行覆寫並熱重載）。
- **`qwen3.5:9b` 急速模式**：使用 Ollama 原生 `think: false` + JSON Schema（僅舊版 `qwen3-vl` 保留相容 prefill），避免思考過程拖慢速度。
- **5 層私隱防線**：
  1. 畫面只留 RAM、零落碟、純本地 Ollama 處理。
  2. 每次截圖前用 Win32 `EnumWindows` 掃描**所有可見視窗**（標題 + 進程名），見到密碼管理器、無痕視窗或銀行分頁即刻 `blocked: true`。
  3. 預設 `crop_mode: active_window`：**只裁切當前前景視窗**，切走隔離分屏嘅私人聊天室、工作列與通知彈窗。
  4. `full_monitor` 模式下自動將 `mask_keywords` 視窗（WhatsApp / Telegram / Gmail 等）**塗黑**。
  5. 輸出摘要經 Regex 二次脫敏（過濾 API Key、卡號、密碼、Email）。

---

## 🚀 啟動與實測

```powershell
cd c:\Users\zero0\Workspace\gemini-pet-desktop\sidecar
.\.venv\Scripts\Activate.ps1

# 1. 實測私隱掃描 + DXGI 擷取 + qwen3.5:9b 實際延遲
python benchmark.py

# 2. 啟動本地 GPU 畫面感知服務（監聽 http://127.0.0.1:8766，附 /debug 五頁籤工作台）
python server.py
```

> 備註：`gpu-vision-sidecar.js` 啟動時會依次尋找 `.venv`、`venv`、`Documents\GeminiPetWorkspace\sidecar-venv`，並仍保留舊版 `gemini-pet-bff\sidecar\.venv` 作 `legacyVenvDir` 後備路徑；在遷移完成前請勿刪除該舊目錄。

---

## 🛠️ 語法與契約驗證

喺 repo 根目錄執行：

```powershell
npm run check
```

會依序驗證所有根目錄 `.js`（`node --check`）、Electron IPC ↔ `../gemini-pet-bff/src/types/electron-pet.d.ts` 契約一致性，以及 `sidecar/**/*.py` 語法與 `vision_settings.default.yaml`。

---

## 🔌 Electron 對接 API（1:1 吻合 `gemini-pet-bff/src/types/electron-pet.d.ts`）

- **`GET http://127.0.0.1:8766/v1/vision/status`**  
  回傳 `ScreenVisionStatus`（`online`, `modelReady`, `model`, `captureBackend`, `cropMode`）。

- **`POST http://127.0.0.1:8766/v1/vision/capture`**  
  Request: `{ "mode": "local_vlm", "userPrompt": "幫我睇下呢個 error", "detail": true, "privacy_keywords": [] }`  
  Response (`ScreenContextResult`): `{ "ok": true, "source": "local_vlm", "app_title": "...", "summary": "...", "mood_hint": "thinking", "resolution": "1600x900", "crop_applied": true, "elapsed_ms": 720.5 }`

- **`POST http://127.0.0.1:8766/v1/vision/proactive-check`**  
  Request: `{ "sensitivity": "balanced", "force": false, "privacy_keywords": [] }`  
  Response (`ProactiveVisionCandidate`): `{ "ok": true, "should_react": true, "app_title": "...", "summary": "...", "mood_hint": "caring", "elapsed_ms": 640.2 }`（畫面無變會直接 `skipped_static: true` 跳過 Ollama）
