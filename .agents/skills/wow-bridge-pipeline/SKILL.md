---
name: wow-bridge-pipeline
description: >-
  Use this skill when editing or debugging the World of Warcraft dual-track
  telemetry pipeline: wow-addon/GeminiPetBridge (Lua), sidecar/vision/wow_bridge.py,
  sidecar/vision/wow_ocr.py, sidecar/vision/wow_vision.py, or WoW ROI calibration.
---

# WoW Bridge Dual-Track Pipeline

WoW telemetry runs on two tracks:
1. **Zero-VLM fast track (<5ms)**: Pixel strip decoded from `GeminiPetBridge.lua` → `wow_bridge.py` (urgent events: death, aggro/OT, tank drop, low HP, party death).
2. **Dual-track fused read**: Bridge telemetry + `wow_ocr.py` (`TARGET` / `TARGET_TOT`) + 720p VLM `visual_scene` in `wow_vision.py`.

## Reference
- See [pixel-protocol.md](./references/pixel-protocol.md) for the v3 pure-binary pixel layout, compatibility rules, and decoder mappings.

## Steps

1. Before changing any cell position, row count, byte packing, or checksum in `wow-addon/GeminiPetBridge/GeminiPetBridge.lua`, plan the **identical** update in `sidecar/vision/wow_bridge.py`.
2. Preserve **Retail 12.0+ Midnight Secret Values** safety (`isSecret` / `safeNum` / `safeStr` / `safeBool`) and **Classic Era / Forever 1.15.x** compatibility in Lua.
3. Keep game-agnostic WinRT OCR logic inside `sidecar/vision/ocr_engine.py`; keep WoW-specific ROI splitting thin inside `sidecar/vision/wow_ocr.py`.
4. Do not duplicate WoW sample storage outside the unified `game_samples.py` flywheel (legacy `wow_golden_samples/` migrates automatically).
5. Install updated addon files via `npm run install:wow-addon` (`wow-addon/install-wow-addon.ps1`).

## Verification

1. Run `node scripts/check-sidecar.mjs` (or `npm run check`) to syntax-check `wow_bridge.py`, `wow_ocr.py`, `wow_vision.py`.
2. Verify live pixel decoding on `http://127.0.0.1:8766/debug` (WoW Bridge tab) or `GET http://127.0.0.1:8766/v1/vision/wow/telemetry`.
3. For manual Lua syntax sanity, verify balanced `function`/`if`/`for`/`end` blocks if `luac` is not installed.
