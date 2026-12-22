from __future__ import annotations

import argparse
import gc
import json
import math
import os
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", r"C:\Users\zero0\GeminiPetTraining\hf_cache")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import httpx
import torch
from PIL import Image
from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig

STAGE_C_DIR = Path(__file__).resolve().parent
if str(STAGE_C_DIR) not in sys.path:
    sys.path.insert(0, str(STAGE_C_DIR))

from dataset_builder import prepare_splits, resolve_samples_dir

BASE_MODEL_ID = "Qwen/Qwen3.5-9B"
ALLOWED_LINEAR_LEAVES = (
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
    "in_proj_qkv",
    "in_proj_z",
    "in_proj_qkvz",
    "out_proj",
)


def pause_sidecar_stream(sidecar_url: str = "http://127.0.0.1:8766") -> bool:
    """Pause Gemini Pet StreamWatcher during training so it doesn't reload Ollama onto GPU."""
    try:
        with httpx.Client(timeout=4.0) as client:
            st = client.get(f"{sidecar_url.rstrip('/')}/v1/vision/stream/status")
            if st.status_code != 200:
                return False
            data = st.json()
            was_enabled = bool((data.get("config") or {}).get("enabled", False)) or bool(data.get("runtime_active", False))
            if was_enabled:
                print("[VRAM] Pausing Sidecar StreamWatcher during Stage C training...")
                client.post(f"{sidecar_url.rstrip('/')}/v1/vision/stream/config", json={"enabled": False})
                client.post(f"{sidecar_url.rstrip('/')}/v1/vision/stream/sync", json={"active": False})
            return was_enabled
    except Exception as exc:
        print(f"[VRAM] Sidecar stream pause skipped ({exc})")
        return False


def resume_sidecar_stream(sidecar_url: str = "http://127.0.0.1:8766") -> None:
    try:
        with httpx.Client(timeout=4.0) as client:
            print("[VRAM] Restoring Sidecar StreamWatcher...")
            client.post(f"{sidecar_url.rstrip('/')}/v1/vision/stream/config", json={"enabled": True})
            client.post(f"{sidecar_url.rstrip('/')}/v1/vision/stream/sync", json={"active": True})
    except Exception as exc:
        print(f"[VRAM] Sidecar stream resume skipped ({exc})")


def unload_ollama_models(ollama_url: str = "http://127.0.0.1:11434") -> None:
    """Free GPU VRAM held by resident Ollama models before starting QLoRA training."""
    try:
        with httpx.Client(timeout=8.0) as client:
            ps = client.get(f"{ollama_url.rstrip('/')}/api/ps")
            if ps.status_code != 200:
                return
            models = ps.json().get("models") or []
            for m in models:
                name = str(m.get("name") or m.get("model") or "").strip()
                if not name:
                    continue
                print(f"[VRAM] Unloading Ollama model '{name}' before training...")
                client.post(
                    f"{ollama_url.rstrip('/')}/api/generate",
                    json={"model": name, "keep_alive": 0, "prompt": ""},
                )
            if models:
                time.sleep(2.0)
    except Exception as exc:
        print(f"[VRAM] Skip Ollama unload ({exc})")


def discover_lm_lora_targets(model: torch.nn.Module) -> tuple[str, list[str]]:
    """Find all language-model linear projection leaf names while strictly excluding vision encoder/projector."""
    matched_leaves: set[str] = set()
    matched_count = 0
    for name, mod in model.named_modules():
        low = name.lower()
        if any(skip in low for skip in ("visual", "vision", "merger", "mm_projector", "lm_head", "embed_tokens")):
            continue
        if "language_model" not in low:
            continue
        leaf = name.split(".")[-1]
        if leaf in ALLOWED_LINEAR_LEAVES and isinstance(mod, torch.nn.Linear):
            matched_leaves.add(leaf)
            matched_count += 1
    if not matched_leaves:
        raise RuntimeError("Could not find language_model linear targets for Qwen3.5 LoRA!")
    sorted_leaves = sorted(matched_leaves)
    regex = r".*language_model.*\.(" + "|".join(re.escape(x) for x in sorted_leaves) + r")$"
    print(f"[LoRA] Matched {matched_count} language_model linear layers across leaves: {sorted_leaves}")
    return regex, sorted_leaves


def build_multimodal_sample(processor: Any, item: dict[str, Any], *, max_image_side: int = 768) -> dict[str, torch.Tensor]:
    img = Image.open(item["image_path"]).convert("RGB")
    if max_image_side > 0 and max(img.width, img.height) > max_image_side:
        scale = max_image_side / float(max(img.width, img.height))
        nw = max(32, int(round(img.width * scale)))
        nh = max(32, int(round(img.height * scale)))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
    msgs_prefix = [
        {"role": "system", "content": item["system_prompt"]},
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {"type": "text", "text": item["user_text"]},
            ],
        },
    ]
    msgs_full = msgs_prefix + [{"role": "assistant", "content": item["assistant_json"]}]

    text_prefix = processor.apply_chat_template(
        msgs_prefix,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    text_full = processor.apply_chat_template(
        msgs_full,
        tokenize=False,
        add_generation_prompt=False,
        enable_thinking=False,
    )

    pref_inputs = processor(text=[text_prefix], images=[img], return_tensors="pt")
    full_inputs = processor(text=[text_full], images=[img], return_tensors="pt")

    prefix_len = int(pref_inputs["input_ids"].shape[1])
    total_len = int(full_inputs["input_ids"].shape[1])
    if prefix_len >= total_len:
        raise RuntimeError(f"Invalid prefix_len={prefix_len} >= total_len={total_len} for {item['id']}")

    labels = full_inputs["input_ids"].clone()
    labels[:, :prefix_len] = -100
    full_inputs["labels"] = labels
    return {k: v for k, v in full_inputs.items() if isinstance(v, torch.Tensor)}


@torch.no_grad()
def evaluate_val_loss(
    model: torch.nn.Module,
    processor: Any,
    val_items: list[dict[str, Any]],
    device: torch.device,
    *,
    max_image_side: int = 768,
) -> float:
    model.eval()
    t0 = time.perf_counter()
    losses: list[float] = []
    for i, item in enumerate(val_items, start=1):
        batch = build_multimodal_sample(processor, item, max_image_side=max_image_side)
        batch = {k: v.to(device) for k, v in batch.items()}
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            out = model(**batch)
        loss_val = float(out.loss.detach().cpu().item())
        del batch, out
        if torch.cuda.memory_reserved() > 15 * (1024**3):
            torch.cuda.empty_cache()
        if math.isfinite(loss_val):
            losses.append(loss_val)
        if i == 1 or i % 10 == 0 or i == len(val_items):
            print(f"  [Val] {i}/{len(val_items)} elapsed={time.perf_counter()-t0:.1f}s cur_avg={sum(losses)/max(1,len(losses)):.4f}")
    model.train()
    return sum(losses) / max(1, len(losses))


def _is_hf_model_cached(model_id: str) -> bool:
    cache_root = Path(os.environ.get("HF_HOME", "")) / "hub" / f"models--{model_id.replace('/', '--')}" / "snapshots"
    if not cache_root.exists():
        return False
    for snap in cache_root.iterdir():
        if snap.is_dir() and (snap / "config.json").exists() and any(snap.glob("*.safetensors")):
            return True
    return False


def merge_lora_to_bf16(base_model_id: str, adapter_dir: Path, merged_dir: Path, processor: Any) -> None:
    print(f"\n[Merge] Loading base BF16 model '{base_model_id}' on CPU for lossless merge...")
    t0 = time.perf_counter()
    local_only = _is_hf_model_cached(base_model_id)
    base = AutoModelForImageTextToText.from_pretrained(
        base_model_id,
        dtype=torch.bfloat16,
        device_map="cpu",
        low_cpu_mem_usage=True,
        use_kernels=False,
        local_files_only=local_only,
    )
    peft_model = PeftModel.from_pretrained(base, str(adapter_dir))
    merged = peft_model.merge_and_unload()
    merged_dir.mkdir(parents=True, exist_ok=True)
    print(f"[Merge] Saving merged BF16 HuggingFace checkpoint to {merged_dir} ...")
    merged.save_pretrained(str(merged_dir), safe_serialization=True, max_shard_size="4GB")
    processor.save_pretrained(str(merged_dir))
    del merged, peft_model, base
    gc.collect()
    print(f"[Merge] Done in {time.perf_counter() - t0:.1f}s!")


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage C: QLoRA fine-tuning of Qwen/Qwen3.5-9B for Gemini Pet.")
    parser.add_argument("--samples-dir", type=str, default="")
    parser.add_argument("--run-dir", type=str, default=r"C:\Users\zero0\GeminiPetTraining\runs\v1")
    parser.add_argument("--base-model", type=str, default=BASE_MODEL_ID)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--lr", type=float, default=1.5e-4)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--val-ratio", type=float, default=0.10)
    parser.add_argument("--minority-oversample", type=int, default=3)
    parser.add_argument("--max-image-side", type=int, default=640)
    parser.add_argument("--no-kernels", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--skip-merge", action="store_true")
    args = parser.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.cuda.manual_seed_all(args.seed)

    samples_dir = resolve_samples_dir(args.samples_dir or None)
    run_dir = Path(args.run_dir).expanduser().resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    print(f"[Data] Preparing aligned Stage C splits from {samples_dir} -> {run_dir}")
    split_summary = prepare_splits(
        samples_dir,
        run_dir,
        val_ratio=args.val_ratio,
        seed=args.seed,
        minority_oversample=args.minority_oversample,
        sync_jsonl=True,
    )
    print(json.dumps(split_summary, ensure_ascii=False, indent=2))

    train_items = json.loads((run_dir / "splits" / "train.json").read_text(encoding="utf-8"))
    val_items = json.loads((run_dir / "splits" / "val.json").read_text(encoding="utf-8"))

    was_stream_active = pause_sidecar_stream()
    try:
        unload_ollama_models()
        free_b, total_b = torch.cuda.mem_get_info(0)
        print(f"[VRAM] GPU free before model load: {free_b/(1024**3):.2f} / {total_b/(1024**3):.2f} GB")

        local_only = _is_hf_model_cached(args.base_model)
        has_fla = False
        try:
            import fla  # noqa: F401
            has_fla = True
        except Exception:
            has_fla = False

        print(
            f"\n[Model] Loading processor & 4-bit NF4 '{args.base_model}' "
            f"(max_image_side={args.max_image_side}, local_files_only={local_only}, fla_triton={has_fla})..."
        )
        processor = AutoProcessor.from_pretrained(args.base_model, local_files_only=local_only)
        bnb_cfg = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
            bnb_4bit_use_double_quant=True,
        )
        model = AutoModelForImageTextToText.from_pretrained(
            args.base_model,
            quantization_config=bnb_cfg,
            dtype=torch.bfloat16,
            device_map={"": 0},
            use_kernels=False,
            local_files_only=local_only,
        )
        model.config.use_cache = False
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})

        # Explicitly freeze vision encoder parameters so Ollama's mmproj remains 100% compatible
        for pname, p in model.named_parameters():
            if "visual" in pname.lower() or "vision" in pname.lower():
                p.requires_grad = False

        target_regex, matched_leaves = discover_lm_lora_targets(model)
        lora_cfg = LoraConfig(
            r=args.lora_r,
            lora_alpha=args.lora_alpha,
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=target_regex,
        )
        model = get_peft_model(model, lora_cfg)
        model.print_trainable_parameters()

        # Sanity-check first sample tokenization & label masking
        device = torch.device("cuda:0")
        sample0 = build_multimodal_sample(processor, train_items[0], max_image_side=args.max_image_side)
        n_tok = int(sample0["input_ids"].shape[1])
        n_sup = int((sample0["labels"] != -100).sum().item())
        print(f"[Sanity] Sample 0: total_tokens={n_tok}, supervised_assistant_tokens={n_sup}")

        trainable_params = [p for p in model.parameters() if p.requires_grad]
        optimizer = torch.optim.AdamW(trainable_params, lr=args.lr, weight_decay=0.01)

        steps_per_epoch = math.ceil(len(train_items) / args.grad_accum)
        total_opt_steps = max(1, steps_per_epoch * args.epochs)
        warmup_steps = max(2, int(round(total_opt_steps * 0.10)))

        def lr_lambda(step: int) -> float:
            if step < warmup_steps:
                return float(step + 1) / float(warmup_steps)
            progress = float(step - warmup_steps) / float(max(1, total_opt_steps - warmup_steps))
            return max(0.05, 0.5 * (1.0 + math.cos(math.pi * min(1.0, progress))))

        scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)

        t_start = time.perf_counter()
        init_val_loss = evaluate_val_loss(model, processor, val_items, device, max_image_side=args.max_image_side)
        print(f"[Eval] Epoch 0 (baseline before training) val_loss = {init_val_loss:.4f}")

        best_val_loss = init_val_loss
        adapter_best_dir = run_dir / "adapter_best"
        adapter_final_dir = run_dir / "adapter_final"
        metrics: dict[str, Any] = {
            "base_model": args.base_model,
            "split_summary": split_summary,
            "lora_r": args.lora_r,
            "lora_alpha": args.lora_alpha,
            "matched_leaves": matched_leaves,
            "epochs": args.epochs,
            "grad_accum": args.grad_accum,
            "lr": args.lr,
            "init_val_loss": round(init_val_loss, 5),
            "epoch_history": [],
        }

        opt_step = 0
        model.train()
        for epoch in range(1, args.epochs + 1):
            ep_t0 = time.perf_counter()
            order = list(range(len(train_items)))
            random.Random(args.seed + epoch).shuffle(order)
            optimizer.zero_grad(set_to_none=True)

            running_loss = 0.0
            running_cnt = 0
            ep_loss_sum = 0.0
            ep_cnt = 0

            for idx_in_ep, sample_idx in enumerate(order, start=1):
                item = train_items[sample_idx]
                s_t0 = time.perf_counter()
                batch = build_multimodal_sample(processor, item, max_image_side=args.max_image_side)
                batch = {k: v.to(device) for k, v in batch.items()}
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    out = model(**batch)
                    raw_loss = out.loss
                    loss = raw_loss / float(args.grad_accum)
                loss.backward()

                lv = float(raw_loss.detach().cpu().item())
                del batch, out, raw_loss, loss
                # Qwen3.5's 248k-vocab logits allocate ~4.8GB contiguous slabs per new max sequence length;
                # flush unused cache slabs before Windows WDDM spills past physical VRAM.
                if torch.cuda.memory_reserved() > 15 * (1024**3):
                    torch.cuda.empty_cache()
                if epoch == 1 and idx_in_ep <= 4:
                    print(f"    [Ep1 micro {idx_in_ep}] loss={lv:.4f} time={time.perf_counter()-s_t0:.2f}s")
                if math.isfinite(lv):
                    running_loss += lv
                    running_cnt += 1
                    ep_loss_sum += lv
                    ep_cnt += 1

                is_step_boundary = (idx_in_ep % args.grad_accum == 0) or (idx_in_ep == len(order))
                if is_step_boundary:
                    torch.nn.utils.clip_grad_norm_(trainable_params, 1.0)
                    optimizer.step()
                    scheduler.step()
                    optimizer.zero_grad(set_to_none=True)
                    opt_step += 1
                    if opt_step <= 3 or opt_step % 5 == 0 or idx_in_ep == len(order):
                        avg_win = running_loss / max(1, running_cnt)
                        cur_lr = scheduler.get_last_lr()[0]
                        vram_gb = torch.cuda.max_memory_allocated() / (1024**3)
                        res_gb = torch.cuda.memory_reserved() / (1024**3)
                        print(
                            f"  [Ep {epoch}/{args.epochs} | Step {opt_step:03d}/{total_opt_steps}] "
                            f"train_loss={avg_win:.4f} lr={cur_lr:.2e} peak_vram={vram_gb:.2f}GB res_vram={res_gb:.2f}GB elapsed={time.perf_counter()-ep_t0:.1f}s"
                        )
                        running_loss = 0.0
                        running_cnt = 0

            ep_train_loss = ep_loss_sum / max(1, ep_cnt)
            val_loss = evaluate_val_loss(model, processor, val_items, device, max_image_side=args.max_image_side)
            ep_sec = time.perf_counter() - ep_t0
            improved = val_loss < best_val_loss
            if improved:
                best_val_loss = val_loss
                adapter_best_dir.mkdir(parents=True, exist_ok=True)
                model.save_pretrained(str(adapter_best_dir))
            print(
                f"[Epoch {epoch}/{args.epochs} DONE in {ep_sec:.1f}s] "
                f"train_loss={ep_train_loss:.4f} | val_loss={val_loss:.4f} {'(*BEST*)' if improved else ''}"
            )
            metrics["epoch_history"].append(
                {
                    "epoch": epoch,
                    "train_loss": round(ep_train_loss, 5),
                    "val_loss": round(val_loss, 5),
                    "improved": improved,
                    "elapsed_sec": round(ep_sec, 1),
                }
            )

        adapter_final_dir.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(str(adapter_final_dir))
        if not adapter_best_dir.exists():
            model.save_pretrained(str(adapter_best_dir))

        metrics["best_val_loss"] = round(best_val_loss, 5)
        metrics["total_train_sec"] = round(time.perf_counter() - t_start, 1)
        (run_dir / "train_metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[Train] Finished in {metrics['total_train_sec']}s! best_val_loss={best_val_loss:.4f} (from {init_val_loss:.4f})")

        # Free GPU training model before CPU BF16 merge
        del model, optimizer, scheduler, trainable_params
        gc.collect()
        torch.cuda.empty_cache()

        if not args.skip_merge:
            merge_lora_to_bf16(args.base_model, adapter_best_dir, run_dir / "merged_hf", processor)
    finally:
        if was_stream_active:
            resume_sidecar_stream()


if __name__ == "__main__":
    main()
