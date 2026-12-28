# Cross-Repo Contract Matrix

## 1. Electron Bridge (`window.electronPet`)
- Provider: `gemini-pet-desktop/preload.js`
- Handler host: `gemini-pet-desktop/main.js`
- Type contract: `gemini-pet-bff/src/types/electron-pet.d.ts` (`ElectronPetBridge`)
- Consumer: `gemini-pet-bff/src/ui/core/desktop-adapter.js` (`[DESKTOP-ADAPTER-ONLY]`)

### Feature-Flag Gate
`DESKTOP_CONTROL_ENABLED` (currently `false`) must match in both `main.js` and `preload.js`.
Gated keys (must be optional `?:` in `ElectronPetBridge`):
- `executeDesktopActions?`
- `getActionsConfig?`
- `saveActionsConfig?`
- `onActionProgress?`

### Special Notes
- `reportProactiveOutcome` maps to `ipcRenderer.invoke('vision:report-outcome', payload)` → `main.js` calls `visionService.reportProactiveOutcome(payload)`.
- `onCursorGaze`, `onGamePerfMode`, `onAtlasJob`, `onProactiveVisionCandidate`, `onVisionConfigUpdated`, `onWaStatus`, `onWaAlert`, `onTogglePanel`, `onDisplaySettings` are event subscriptions returning unsubscribe functions.

## 2. Sidecar HTTP (`http://127.0.0.1:8766`)
- Server: `gemini-pet-desktop/sidecar/server.py`
- Primary client: `gemini-pet-desktop/screen-vision-service.js`
- Health probe: `GET /health` or `GET /v1/vision/status` (`gpu-vision-sidecar.js`)
- Workbench UI: `GET /debug` (or `/`)
- Core groups:
  - Capture / proactive: `/v1/vision/capture`, `/v1/vision/proactive-check`, `/v1/vision/latest-frame`, `/v1/vision/frame/<id>`
  - Stream & logs: `/v1/vision/stream/*`, `/v1/vision/logs*`
  - Atlas (Stage A): `/v1/vision/atlas/*`, `/v1/vision/jobs/pop`, `/v1/vision/jobs/complete`
  - Samples (Stage B): `/v1/vision/samples/*`
  - WoW Bridge/Profile: `/v1/vision/wow/*`

## 3. BFF Cloud Routes (`gemini-pet-bff/src/index.ts`)
- Chat & lifecycle: `/health`, `/v1/pet/interact`, `/v1/pet/interact/resume`, `/v1/pet/state`, `/v1/pet/lifecycle/tick`, `/v1/pet/care`, `/v1/pet/history`, `/v1/pet/skills`, `/v1/stickers`
- Vision & reactions: `/v1/pet/screen-react`, `/v1/pet/reactions`, `/v1/pet/reactions/log`
- Stage A / B cloud helpers: `/v1/pet/atlas/auto-calibrate`, `/v1/pet/atlas/identify`, `/v1/pet/atlas/identify-batch`, `/v1/pet/samples/teacher-label`
- Dream / persona / models / WhatsApp: `/v1/pet/dream/trigger`, `/v1/pet/diaries`, `/v1/pet/persona`, `/v1/pet/persona/rollback`, `/v1/pet/proactive*`, `/v1/pet/models/*`, `/v1/pet/whatsapp/*`
