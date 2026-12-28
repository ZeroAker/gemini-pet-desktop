---
name: stage-c-lora-ops
description: >-
  Use this skill when running, troubleshooting, or modifying the Stage C local
  Qwen3.5 LoRA training, Ollama export, or A/B evaluation scripts under
  sidecar/stage_c/ (dataset_builder.py, train_qwen35_lora.py, export_ollama.py,
  eval_ab.py, run_stage_c.py).
---

# Stage C LoRA Training & Evaluation Workflow

All training artifacts, datasets, and venvs live **outside** the repo under `C:\Users\zero0\GeminiPetTraining\` (`runs/<version>/` and `.venv312\Scripts\python.exe`). Never write weights, checkpoints, or datasets into `gemini-pet-desktop/`.

## Reference
- See [stage-c-commands.md](./references/stage-c-commands.md) for exact script flags, defaults, and output paths.

## Standard Pipeline (`run_stage_c.py`)

1. Ensure Stage B samples are curated/approved (via `/debug` Stage B tab or `game_samples.py`) before building a new dataset version.
2. Always use a **new** `--version` tag (e.g., `v2`, `v3`) so the previous Ollama model remains intact for instant rollback.
3. Run the end-to-end wrapper:
   `python sidecar/stage_c/run_stage_c.py --version <ver> --epochs 3 --outtype q8_0 --minority-oversample 3`
   which runs in order:
   1. `train_qwen35_lora.py` → trains LoRA & splits `splits/val.json`
   2. `export_ollama.py` → converts & registers `qwen3.5-pet:<ver>` in Ollama
   3. `eval_ab.py` → benchmarks baseline `qwen3.5:9b` vs `qwen3.5-pet:<ver>` and writes `eval_ab_report.json`
4. Promote the candidate tag in `Documents\GeminiPetWorkspace\vision_settings.yaml` only after reviewing `eval_ab_report.json` against `qwen3.5:9b`.
5. To roll back, revert `vlm.model` in `Documents\GeminiPetWorkspace\vision_settings.yaml` (hot-reloads automatically).

## Verification

1. After editing any script in `sidecar/stage_c/`, run `node scripts/check-sidecar.mjs`.
2. Double-check default paths remain under `C:\Users\zero0\GeminiPetTraining\`.
