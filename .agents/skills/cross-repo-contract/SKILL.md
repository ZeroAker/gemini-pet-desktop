---
name: cross-repo-contract
description: >-
  Use this skill whenever adding, removing, or changing Electron IPC channels
  (main.js / preload.js), window.electronPet TypeScript definitions
  (gemini-pet-bff/src/types/electron-pet.d.ts), Sidecar HTTP endpoints (sidecar/server.py),
  or BFF API contracts consumed by the desktop client.
---

# Cross-Repo Contract Workflow

This project spans three runtime boundaries across two sibling repos:
`gemini-pet-desktop/main.js` ↔ `preload.js` ↔ `gemini-pet-bff/src/types/electron-pet.d.ts` ↔ `src/ui/core/desktop-adapter.js`, plus `screen-vision-service.js` ↔ `sidecar/server.py` (`127.0.0.1:8766`).

## Reference
- See [contract-matrix.md](./references/contract-matrix.md) for the exact boundaries, feature-flag gates, and route groups.

## Steps

1. Whenever changing an Electron IPC method or channel:
   - Update `ipcMain.handle` / `ipcMain.on` / `webContents.send` in `main.js`.
   - Update `contextBridge.exposeInMainWorld('electronPet', ...)` in `preload.js`.
   - Update `ElectronPetBridge` in `../gemini-pet-bff/src/types/electron-pet.d.ts`.
   - If the method is gated by `DESKTOP_CONTROL_ENABLED`, keep the flag identical in both `main.js` and `preload.js`, and mark the property **optional (`?:`)** in `electron-pet.d.ts`.
2. Whenever changing a Sidecar HTTP route in `sidecar/server.py`:
   - Check matching callers in `screen-vision-service.js`, `gpu-vision-sidecar.js`, and `sidecar/vision/debug_ui.py`.
3. Whenever changing a BFF `/v1/pet/*` endpoint consumed by desktop automation or UI:
   - Check both `gemini-pet-bff/src/index.ts` and callers in `gemini-pet-bff/src/ui/core/desktop-adapter.js` or `gemini-pet-desktop/main.js`.

## Verification

1. Run `node scripts/check-contracts.mjs` from `gemini-pet-desktop/` (checks `DESKTOP_CONTROL_ENABLED` sync, `preload.js` ↔ `main.js` IPC channels, `preload.js` ↔ `electron-pet.d.ts` keys & optionality, and `screen-vision-service.js` ↔ `sidecar/server.py` `/v1/vision/*` routes).
2. Run `npm run check` in `gemini-pet-desktop/` and, if BFF types or UI changed, `npm run check` in `gemini-pet-bff/`.
