# Gemini Pet Desktop — 專案架構與開發規範

本專案為配合 `gemini-pet-bff`（Cloudflare Workers）使用之 **Windows Electron 透明桌面寵物客戶端**、**本機 Python GPU Vision Sidecar**、**Stage C 本地微調腳本**與 **WoW 原生 Lua 橋接插件**。

> 所有個人化設定、圖鑑、訓練範例、ONNX 模型與 LoRA 產物一律存放於 repo 之外（`Documents\GeminiPetWorkspace\`、`%APPDATA%\gemini-pet-desktop\` 與 `C:\Users\zero0\GeminiPetTraining\`），禁止寫入專案目錄。

## 目錄架構
- Electron 主程式層（CommonJS）：`main.js`、`preload.js`、`settings-ui.js`、`screen-vision-service.js`、`gpu-vision-sidecar.js`、`local-actions-service.js`、`whatsapp-service.js`。
- `sidecar/`：本機 Python HTTP 服務（`127.0.0.1:8766`），核心入口 `server.py`、`mcp_wow_server.py`、`config/vision_settings.default.yaml`。
- `sidecar/vision/`：純 RAM 擷取、隱私守衛、2-Stage 串流監控、WoW 雙軌融合、通用遊戲圖鑑（Atlas）、Stage B 範例庫與 `/debug` 工作台。
- `sidecar/stage_c/`：Dataset 建置、Qwen3.5 LoRA 訓練、Ollama 匯出與 A/B 評測腳本。
- `wow-addon/GeminiPetBridge/`：只讀像素遙測 Lua 插件（協議必須與 `sidecar/vision/wow_bridge.py` 1:1 同步）。

## 開發與安全鐵律
1. **跨程序 / 跨 Repo 契約同步**：
   - `DESKTOP_CONTROL_ENABLED` 必須在 `main.js` 與 `preload.js` 保持同步。
   - 新增或修改 `preload.js` 暴露之 `window.electronPet` 方法或 IPC channel 時，必須同步更新 `main.js` 與 `../gemini-pet-bff/src/types/electron-pet.d.ts`。
   - 新增或修改 `sidecar/server.py` HTTP 端點時，確認 `screen-vision-service.js` 呼叫路徑一致。
2. **資料隔離與打包規則**：
   - 修改 `package.json` 的 `build.extraResources` 時，不可移除 `!.venv/**`、`!**/__pycache__/**`、`!config/vision_settings.yaml` 等排除項。
   - 切勿依賴寫死個人設定進 repo；預設設定模板只改 `sidecar/config/vision_settings.default.yaml`。
3. **禁止觸碰機密與系統目錄**：不可讀寫 `.git/`、`node_modules/`、`sidecar/.venv/`、`venv/`、`__pycache__/`、`dist/`、`.env*`、`.dev.vars*`、`package-lock.json` 與二進位資產（`assets/*.ico`、`*.png`、`*.p2lrt`、`*.wasm`）。
   - 注意：`gpu-vision-sidecar.js` 目前仍將 `gemini-pet-bff/sidecar/.venv` 列為 `legacyVenvDir` 後備路徑，不可擅自刪除。
4. **禁止執行 Git / PR 指令**：修改並通過驗證即可結束。
5. **驗證規範**：修改完成後執行 `npm run check`（執行 `scripts/check-js.mjs`、`scripts/check-contracts.mjs`、`scripts/check-sidecar.mjs`）；單改 `.mjs` 腳本請執行 `node --check <file>`。

## 專案 Skills（按需載入）
- `.agents/skills/cross-repo-contract/SKILL.md`：改 Electron IPC、`electron-pet.d.ts`、Sidecar HTTP 或 BFF `/v1/pet/*` 契約時使用。
- `.agents/skills/sidecar-vision-debug/SKILL.md`：排查擷取、隱私封鎖、2-Stage 串流、Atlas 或 Stage B 範例飛輪問題時使用。
- `.agents/skills/wow-bridge-pipeline/SKILL.md`：修改或除錯 `GeminiPetBridge.lua`、`wow_bridge.py`、`wow_ocr.py`、`wow_vision.py` 時使用。
- `.agents/skills/stage-c-lora-ops/SKILL.md`：執行或修改 `sidecar/stage_c/` 訓練、匯出 Ollama 與 A/B 評測流程時使用。
