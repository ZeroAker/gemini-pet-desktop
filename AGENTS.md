# Repository Guide for AI Agents — `gemini-pet-desktop`

Windows Electron transparent desktop pet client, local Python GPU Vision Sidecar (`127.0.0.1:8766`), Stage C LoRA scripts, and WoW Lua bridge addon. Personal configs/models/samples live outside the repo (`Documents\GeminiPetWorkspace\`, `C:\Users\zero0\GeminiPetTraining\`, `C:\Users\zero0\GeminiPetTTS\`). For full security/packaging rules and project skills, see [`./GEMINI.md`](./GEMINI.md).

## Commands
- Full verification: `npm run check` (`check-js.mjs` + `check-contracts.mjs` + `check-sidecar.mjs`)
- JS syntax (root + `lib/` + `scripts/`): `npm run check:js`
- Cross-repo IPC / d.ts / Sidecar routes: `npm run check:contracts`
- Sidecar Python `py_compile` + YAML: `npm run check:sidecar`
- Install WoW addon: `npm run install:wow-addon`
- Modularity audit: `node C:\Users\zero0\.gemini\config\skills\ai-modular-repo\scripts\audit_repo.mjs .`

## Module Map
| Module / Path | Responsibility | Public Entry | May Import |
| :--- | :--- | :--- | :--- |
| `main.js` & `preload.js` | Composition root, `DESKTOP_CONTROL_ENABLED`, IPC handlers/senders, `window.electronPet` bridge | `main.js` / `preload.js` | `lib/main/*`, root facades |
| `lib/main/` | Config store, setup HTML, window helpers, pet window controller, tray menu, gaze tracker, runtime loops | per-file | `lib/settings/shared-theme.js` |
| `settings-ui.js` & `lib/settings/` | Desktop display settings UI, shared Obsidian Violet `--gp-*` theme, client script | `settings-ui.js` | `lib/settings/*` |
| `local-actions-service.js` & `lib/actions/` | Pure safety policy, clipboard/files, app/PowerShell, GUI input | `local-actions-service.js` | `lib/actions/*` |
| `screen-vision-service.js` & `lib/vision/` | `SIDECAR_ROUTES` literal map, vision defaults, sanitize, prompt store, activity memory, fallback capture, Ollama client, sidecar bridge | `screen-vision-service.js` | `lib/vision/*` |
| `gpu-vision-sidecar.js` & `whatsapp-service.js` | Python sidecar lifecycle/health monitor & Baileys WhatsApp alert service | per-file | Node/Electron |
| `sidecar/server.py` & `sidecar/server_handlers/` | Sidecar HTTP route literal tables & modular request handlers | `sidecar/server.py` | `server_handlers/*`, `vision/*` |
| `sidecar/vision/atlas/` | Stage A DINOv2 Atlas config, checks, CRUD, queue, discovery, match | `vision/game_atlas.py` | `vision/atlas/*` |
| `sidecar/vision/wow/` | WoW dual-track vision & pixel bridge decoder (1:1 with Lua addon) | `vision/wow_vision.py`, `vision/wow_bridge.py` | `vision/wow/*` |
| `sidecar/vision/stream/` | 2-stage stream watcher, frame diff, precheck/scout/analyze ticks | `vision/stream_watcher.py` | `vision/stream/*` |
| `sidecar/vision/samples/` | Stage B sample store & flywheel harvest/job helpers | `vision/game_samples.py` | `vision/samples/*` |
| `sidecar/vision/vlm/` | Ollama VLM prompts, request builder, parsers, HTTP client (`think: false`) | `vision/vlm_client.py` | `vision/vlm/*` |
| `sidecar/vision/debug_ui_assets/` | `/debug` 6-tab static template (`template.html`, `styles.css`, ordered `js/*.js`) | `vision/debug_ui.py` (`DEBUG_HTML`) | static files via UTF-8 `replace` |
| `sidecar/stage_c/` | Qwen3.5 LoRA dataset, train, Ollama export, A/B eval scripts | `run_stage_c.py` | `vision/*` |
| `wow-addon/GeminiPetBridge/` | Read-only pixel telemetry Lua addon (synced 1:1 with `wow_bridge.py`) | `GeminiPetBridge.lua` | WoW client API |

## Where to Put New Code
- New Electron helper → `lib/<domain>/<name>.js` (auto-packaged via `"lib/**/*.js"` in `package.json` `build.files` and checked by `check-js.mjs`).
- New IPC channel → keep `ipcMain.handle/on` & `webContents.send` literals in `main.js`, mirror in `preload.js`, and update `../gemini-pet-bff/src/types/electron-pet.d.ts`.
- New Sidecar HTTP route → register literal in `sidecar/server.py` (`GET_EXACT_ROUTES`/`GET_PREFIX_ROUTES`/`POST_ROUTES`), implement handler in `sidecar/server_handlers/`, and keep `SIDECAR_ROUTES` in `screen-vision-service.js` synced.
- New `/debug` JS logic → add/edit ordered slice under `sidecar/vision/debug_ui_assets/js/` and list it in `JS_PARTS` inside `debug_ui.py`.
- Personal configs, models, training datasets, or TTS engines → outside repo (`Documents\GeminiPetWorkspace\`, `C:\Users\zero0\GeminiPetTraining\`, `C:\Users\zero0\GeminiPetTTS\`).

## Modularity Rules
- Target 80–350 lines per hand-written file; split before > 500 lines (> 20 KB).
- Preserve thin top-level facades (`game_atlas.py`, `wow_vision.py`, `wow_bridge.py`, `stream_watcher.py`, `game_samples.py`, `vlm_client.py`) so imports remain backward-compatible.
- No circular imports. Use `PYTHONPYCACHEPREFIX` pointing to a temp dir during ad-hoc Python import checks.
- Keep `DESKTOP_CONTROL_ENABLED` synced between `main.js` and `preload.js`. Update this Module Map when adding/renaming a module.

## Known Exceptions
- `assets/live2d/p2l.js` (1,162 lines): bundled third-party Live2D runtime asset; do not refactor.
- `sidecar/vision/` keeps 18 top-level files intentionally as backward-compatible facades & core vision helpers (new splits go under domain subpackages).
