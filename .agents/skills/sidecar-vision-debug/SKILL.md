---
name: sidecar-vision-debug
description: >-
  Use this skill when debugging or modifying the local Python GPU Vision Sidecar
  (sidecar/server.py, sidecar/vision/*), including capture failures, privacy blocking,
  2-stage stream watching, DINOv2 Atlas recognition, Stage B sample flywheel,
  job_broker cloud jobs, or the /debug 5-tab workbench.
---

# Sidecar Vision Pipeline Debug Runbook

Many files under `sidecar/` are large (`debug_ui.py` ~2,960 lines, `game_atlas.py` ~2,525 lines, `wow_vision.py` ~2,180 lines, `server.py` ~1,700 lines, `stream_watcher.py` ~1,500 lines). Follow the pipeline stage order and search for specific functions instead of reading entire files.

## Reference
- See [pipeline-and-files.md](./references/pipeline-and-files.md) for the exact stage flow, file map, and external workspace data paths.

## Triage Order

1. **Startup / Python env**: Check `gpu-vision-sidecar.js` (`resolvePythonExecutable`) — order is `GPU_VISION_PYTHON` → `sidecar/.venv` → `sidecar/venv` → `Documents\GeminiPetWorkspace\sidecar-venv` → `legacyVenvDir` (`gemini-pet-bff/sidecar/.venv`) → `python`.
2. **Capture / Privacy (`capture.py`, `privacy.py`)**: Verify `bettercam` DXGI vs `mss` fallback, `crop_mode` (`active_window` vs `full_monitor`), and `block_keywords` / `block_processes` in `Documents\GeminiPetWorkspace\vision_settings.yaml` (template: `sidecar/config/vision_settings.default.yaml`).
3. **2-Stage Stream (`stream_watcher.py`)**:
   - Gate 1: `frame_diff_threshold` skipping static screens.
   - Stage 1: low-res fast scout via Ollama VLM (`qwen3.5:9b`, `think: false`).
   - Stage 2: dispatches through `vision_pipeline.py` to WoW dual-track or generic game Atlas + Few-Shot.
4. **Stage A Atlas (`game_atlas.py`, `visual_embedder.py`)**: Check ONNX model availability (`dinov2_small.onnx` in `Documents\GeminiPetWorkspace\models\`), ROI calibration slots, and multi-Boss (1–4) splitting.
5. **Stage B Samples & Cloud Jobs (`game_samples.py`, `job_broker.py`)**: Trace `/v1/vision/jobs/pop` → Electron `vision:atlas-job` → BFF `/v1/pet/atlas/*` or `/v1/pet/samples/teacher-label` → `/v1/vision/jobs/complete`.
6. **UI Inspection**: Open `http://127.0.0.1:8766/debug` with Chrome DevTools to inspect live logs, stream state, Atlas, WoW ROI calibration, and Stage B drafts.

## Verification

1. Run `node scripts/check-sidecar.mjs` (validates `vision_settings.default.yaml` sections/YAML and runs `py_compile` to a temp cache dir without polluting `__pycache__`).
2. Run `node scripts/check-contracts.mjs` if any `/v1/vision/*` route or payload changed.
3. Never write personal config, samples, or model weights inside the repo; keep them in `Documents\GeminiPetWorkspace\`.
