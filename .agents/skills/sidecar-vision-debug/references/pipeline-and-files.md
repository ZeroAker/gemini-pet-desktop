# Sidecar Vision Pipeline & File Map

## Stage Flow
`capture.py` (DXCam / MSS, RAM-only)
→ `privacy.py` (Win32 `EnumWindows` block + `mask_keywords` + regex text redaction)
→ `stream_watcher.py` (Gate 1 pixel diff → Stage 1 Ollama scout)
→ `vision_pipeline.py` (Stage 2 dual-track dispatch)
  - WoW path: `wow_bridge.py` + `wow_ocr.py` + `wow_vision.py`
  - Generic game path: `game_atlas.py` + `visual_embedder.py` + `game_samples.py`
→ `job_broker.py` (queues Stage A Atlas & Stage B Teacher cloud jobs for Electron relay)
→ `server.py` (HTTP `127.0.0.1:8766`) + `debug_ui.py` (`/debug` 5-tab workbench)

## Supporting Modules
- `config.py`: Hot-reloads `vision_settings.yaml` and app hint rules.
- `ocr_engine.py`: Shared persistent Windows WinRT OCR engine (game-agnostic).
- `vlm_client.py`: Ollama structured JSON inference client (`think: false` for Qwen3.5/Qwen4; legacy prefill only for `qwen3-vl`).
- `scene_classifier.py`, `error_detector.py`: Scene/error classification helpers.
- `mcp_wow_server.py`: MCP query server exposing WoW telemetry.
- `benchmark.py`: Local DXGI + VLM latency benchmark.

## Default Config (`sidecar/config/vision_settings.default.yaml`)
- Server: `127.0.0.1:8766`
- Capture: `backend: "auto"`, `crop_mode: "active_window"`, `proactive_max_width/height: 2560x1440`, `detail_max_width/height: 2560x1440`, `frame_diff_threshold: 1.8`
- VLM: `http://127.0.0.1:11434`, `model: "qwen3.5:9b"`, `think: false`, `keep_alive: "30m"`, `timeout_sec: 24.0`, `num_predict: 420`

## External Runtime Data Paths (outside repo)
- Personal settings, Atlas, samples, ONNX (`dinov2_small.onnx`): `Documents\GeminiPetWorkspace\` (or OneDrive-redirected equivalent)
- Electron app data: `%APPDATA%\gemini-pet-desktop\`
- Stage C training runs / venv: `C:\Users\zero0\GeminiPetTraining\`
