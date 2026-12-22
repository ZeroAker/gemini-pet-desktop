from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

DEFAULT_LLAMA_CPP = Path(r"C:\Users\zero0\GeminiPetTraining\llama.cpp")


def find_ollama_mmproj_blob(base_ollama_model: str = "qwen3.5:9b") -> Path:
    """Inspect `ollama show <base> --modelfile` and pick the smaller vision projector (mmproj) blob."""
    out = subprocess.check_output(
        ["ollama", "show", base_ollama_model, "--modelfile"],
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    blobs: list[tuple[int, Path]] = []
    for line in out.splitlines():
        m = re.match(r"^\s*FROM\s+(.+?)\s*$", line)
        if not m:
            continue
        p = Path(m.group(1).strip().strip('"'))
        if p.exists() and p.is_file():
            blobs.append((p.stat().st_size, p))
    if len(blobs) < 2:
        raise RuntimeError(f"Expected 2 FROM blobs (LLM + mmproj) in `{base_ollama_model}`, found: {blobs}")
    blobs.sort(key=lambda pair: pair[0])
    mmproj_size, mmproj_path = blobs[0]
    print(f"[Ollama] Reusing stock mmproj blob: {mmproj_path} ({mmproj_size / (1024**2):.1f} MB)")
    return mmproj_path


def convert_merged_hf_to_gguf(
    merged_hf_dir: Path,
    gguf_out_path: Path,
    *,
    llama_cpp_dir: Path = DEFAULT_LLAMA_CPP,
    outtype: str = "q8_0",
) -> Path:
    converter = llama_cpp_dir / "convert_hf_to_gguf.py"
    if not converter.exists():
        raise FileNotFoundError(f"Missing llama.cpp converter: {converter}")
    gguf_out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(converter),
        str(merged_hf_dir),
        "--outtype",
        outtype,
        "--outfile",
        str(gguf_out_path),
    ]
    print(f"[GGUF] Running: {' '.join(cmd)}")
    t0 = time.perf_counter()
    subprocess.run(cmd, check=True)
    size_gb = gguf_out_path.stat().st_size / (1024**3)
    print(f"[GGUF] Exported {gguf_out_path} ({size_gb:.2f} GB) in {time.perf_counter() - t0:.1f}s")
    return gguf_out_path


def create_ollama_vision_model(
    gguf_path: Path,
    mmproj_path: Path,
    ollama_tag: str,
    modelfile_path: Path,
) -> None:
    modelfile_text = (
        f"FROM {gguf_path}\n"
        f"FROM {mmproj_path}\n"
        "TEMPLATE {{ .Prompt }}\n"
        "RENDERER qwen3.5\n"
        "PARSER qwen3.5\n"
        "PARAMETER presence_penalty 1.5\n"
        "PARAMETER temperature 1\n"
        "PARAMETER top_k 20\n"
        "PARAMETER top_p 0.95\n"
    )
    modelfile_path.write_text(modelfile_text, encoding="utf-8")
    print(f"[Ollama] Creating model `{ollama_tag}` from {modelfile_path} ...")
    subprocess.run(["ollama", "create", ollama_tag, "-f", str(modelfile_path)], check=True)
    print(f"[Ollama] Model `{ollama_tag}` registered successfully!")


def smoke_test_ollama_vision(ollama_tag: str, test_image_path: Path | None, ollama_url: str = "http://127.0.0.1:11434") -> None:
    if test_image_path is None or not test_image_path.exists():
        print("[Smoke] No test image supplied; skipping vision smoke test.")
        return
    img_b64 = base64.b64encode(test_image_path.read_bytes()).decode("ascii")
    payload = {
        "model": ollama_tag,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.0, "num_predict": 160},
        "messages": [
            {"role": "user", "content": "用繁體中文一句話講出呢張遊戲截圖入面見到咩。", "images": [img_b64]},
        ],
    }
    t0 = time.perf_counter()
    with httpx.Client(timeout=120.0) as client:
        resp = client.post(f"{ollama_url.rstrip('/')}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()
    content = str((data.get("message") or {}).get("content") or "").strip()
    print(f"[Smoke] `{ollama_tag}` vision OK ({(time.perf_counter()-t0)*1000:.0f}ms): {content[:180]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert merged Qwen3.5-9B HF checkpoint to GGUF and register in Ollama.")
    parser.add_argument("--run-dir", type=str, default=r"C:\Users\zero0\GeminiPetTraining\runs\v1")
    parser.add_argument("--ollama-tag", type=str, default="qwen3.5-pet:v1")
    parser.add_argument("--base-ollama-model", type=str, default="qwen3.5:9b")
    parser.add_argument("--outtype", type=str, default="q8_0", choices=["q8_0", "f16", "bf16"])
    parser.add_argument("--llama-cpp-dir", type=str, default=str(DEFAULT_LLAMA_CPP))
    parser.add_argument("--skip-convert", action="store_true")
    args = parser.parse_args()

    run_dir = Path(args.run_dir).expanduser().resolve()
    merged_dir = run_dir / "merged_hf"
    size_slug = "4b" if "4b" in args.base_ollama_model.lower() else ("2b" if "2b" in args.base_ollama_model.lower() else "9b")
    gguf_path = run_dir / f"qwen3.5-{size_slug}-pet-{args.outtype}.gguf"
    modelfile_path = run_dir / "Modelfile"

    if not args.skip_convert:
        convert_merged_hf_to_gguf(
            merged_dir,
            gguf_path,
            llama_cpp_dir=Path(args.llama_cpp_dir),
            outtype=args.outtype,
        )

    mmproj_path = find_ollama_mmproj_blob(args.base_ollama_model)
    create_ollama_vision_model(gguf_path, mmproj_path, args.ollama_tag, modelfile_path)

    val_json = run_dir / "splits" / "val.json"
    test_img = None
    if val_json.exists():
        val_items = json.loads(val_json.read_text(encoding="utf-8"))
        if val_items:
            test_img = Path(val_items[0]["image_path"])
    smoke_test_ollama_vision(args.ollama_tag, test_img)


if __name__ == "__main__":
    main()
