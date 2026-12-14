from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

STAGE_C_DIR = Path(__file__).resolve().parent
DEFAULT_VENV_PY = Path(r"C:\Users\zero0\GeminiPetTraining\.venv312\Scripts\python.exe")


def main() -> None:
    parser = argparse.ArgumentParser(description="One-command Stage C pipeline: train -> export Ollama -> A/B eval.")
    parser.add_argument("--version", type=str, default="v1", help="Run/tag version name (e.g. v1, v2)")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--outtype", type=str, default="q8_0", choices=["q8_0", "f16", "bf16"])
    parser.add_argument("--minority-oversample", type=int, default=3)
    parser.add_argument("--python", type=str, default=str(DEFAULT_VENV_PY))
    args = parser.parse_args()

    py = args.python if Path(args.python).exists() else sys.executable
    run_dir = Path(r"C:\Users\zero0\GeminiPetTraining\runs") / args.version
    tag = f"qwen3.5-pet:{args.version}"

    subprocess.run(
        [
            py,
            str(STAGE_C_DIR / "train_qwen35_lora.py"),
            "--run-dir",
            str(run_dir),
            "--epochs",
            str(args.epochs),
            "--minority-oversample",
            str(args.minority_oversample),
        ],
        check=True,
    )
    subprocess.run(
        [
            py,
            str(STAGE_C_DIR / "export_ollama.py"),
            "--run-dir",
            str(run_dir),
            "--ollama-tag",
            tag,
            "--outtype",
            args.outtype,
        ],
        check=True,
    )
    subprocess.run(
        [
            py,
            str(STAGE_C_DIR / "eval_ab.py"),
            "--val-json",
            str(run_dir / "splits" / "val.json"),
            "--baseline",
            "qwen3.5:9b",
            "--candidate",
            tag,
            "--out-report",
            str(run_dir / "eval_ab_report.json"),
        ],
        check=True,
    )


if __name__ == "__main__":
    main()
