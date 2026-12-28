# Stage C Script Flags & Defaults (`sidecar/stage_c/`)

Default training Python (`run_stage_c.py`): `C:\Users\zero0\GeminiPetTraining\.venv312\Scripts\python.exe` (falls back to `sys.executable`).
Default run root: `C:\Users\zero0\GeminiPetTraining\runs\<version>`

## `run_stage_c.py` (End-to-End Wrapper)
- `--version` (default `v1`) — creates run dir & Ollama tag `qwen3.5-pet:<version>`
- `--epochs` (default `3`)
- `--outtype` (`q8_0` | `f16` | `bf16`, default `q8_0`)
- `--minority-oversample` (default `3`)
- `--python` (override training venv path)

## `dataset_builder.py`
- `--samples-dir` (default `""`)
- `--out-dir` (default `C:\Users\zero0\GeminiPetTraining\runs\v1`)
- `--val-ratio` (default `0.10`)
- `--seed` (default `42`)
- `--minority-oversample` (default `3`)

## `train_qwen35_lora.py`
- `--samples-dir`, `--run-dir`, `--base-model`, `--epochs` (`3`), `--grad-accum` (`8`), `--lr` (`1.5e-4`)
- `--lora-r` (`16`), `--lora-alpha` (`32`), `--val-ratio` (`0.10`), `--minority-oversample` (`3`)
- `--max-image-side` (`640`), `--no-kernels`, `--seed` (`42`), `--skip-merge`

## `export_ollama.py`
- `--run-dir`, `--ollama-tag` (`qwen3.5-pet:v1`), `--base-ollama-model` (`qwen3.5:9b`)
- `--outtype` (`q8_0` | `f16` | `bf16`), `--llama-cpp-dir`, `--skip-convert`

## `eval_ab.py`
- `--val-json` (required; usually `<run-dir>/splits/val.json`)
- `--baseline` (`qwen3.5:9b`), `--candidate` (`qwen3.5-pet:v1`)
- `--ollama-url` (`http://127.0.0.1:11434`), `--out-report`
