from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path
from typing import Any

SIDECAR_DIR = Path(__file__).resolve().parent.parent
if str(SIDECAR_DIR) not in sys.path:
    sys.path.insert(0, str(SIDECAR_DIR))

from vision.vlm_client import (
    DEFAULT_PROACTIVE_USER_SUFFIX,
    PROACTIVE_SYSTEM_PROMPT_BASE,
    SENSITIVITY_RULES,
)
from vision.wow_vision import WOW_SYSTEM_PROMPT_BASE

DEFAULT_SAMPLES_DIR = Path.home() / "OneDrive" / "文件" / "GeminiPetWorkspace" / "game_samples"

BRIDGE_DUAL_TRACK_RULE = (
    "BRIDGE + VISUAL DUAL-TRACK RULE (CRITICAL):\n"
    "GeminiPetBridge ALREADY supplies 100% exact zone, HP%, resource%, group count, and target name/HP%. "
    "Your PRIMARY VALUE is seeing the actual 3D game screen that Bridge CANNOT see!\n"
    "- In `visual_scene` (Traditional Chinese, 15-65 chars): NEVER repeat HP%/resource%/zone numbers. "
    "Report concrete visual facts from the screenshot: mount/flying/swimming/combat pose, visible mob pack size, "
    "boss model/ground AoE/spell effects, architecture/scenery, or open UI panels (Auction House, bags, talent tree, map, quest dialog, loot roll).\n"
    "- In `summary` (Traditional Chinese, 1 sentence): Fuse BOTH the Bridge context AND your `visual_scene` observation naturally."
)


def resolve_samples_dir(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    candidates = [
        DEFAULT_SAMPLES_DIR,
        Path.home() / "Documents" / "GeminiPetWorkspace" / "game_samples",
        Path.home() / "OneDrive" / "Documents" / "GeminiPetWorkspace" / "game_samples",
    ]
    for p in candidates:
        if (p / "samples.json").exists():
            return p
    return DEFAULT_SAMPLES_DIR


def build_aligned_prompts(sample: dict[str, Any]) -> tuple[str, str]:
    """Build (system_prompt, user_text) aligned 1:1 with live vlm_client.py / wow_vision.py runtime."""
    gid = str(sample.get("game_id") or "general").strip()
    gname = str(sample.get("game_name") or gid).strip()
    gt_hints = str(sample.get("ground_truth_hints") or "").strip()
    is_wow = gid.startswith("wow")

    if is_wow:
        ver_label = "WoW Forever (魔獸世界：永恆版)" if "forever" in gid else "WoW Retail (魔獸世界：正式服)"
        sys_parts = [WOW_SYSTEM_PROMPT_BASE]
        if gt_hints:
            sys_parts.append(gt_hints[:1600])
            if "GEMINIPETBRIDGE" in gt_hints.upper():
                sys_parts.append(BRIDGE_DUAL_TRACK_RULE)
        sys_parts.append(SENSITIVITY_RULES["balanced"])
        system_prompt = "\n\n".join(sys_parts)
        user_text = (
            f"Version: {ver_label} | App: 魔獸世界 | Window: 魔獸世界\n"
            "Analyze this World of Warcraft frame and return ONLY strict JSON."
        )
        return system_prompt, user_text

    sys_parts = [PROACTIVE_SYSTEM_PROMPT_BASE]
    if gt_hints:
        sys_parts.append(gt_hints[:1600])
    sys_parts.append(SENSITIVITY_RULES["balanced"])
    system_prompt = "\n\n".join(sys_parts)
    user_text = f"Active app: {gname} | Window: {gname}\n{DEFAULT_PROACTIVE_USER_SUFFIX}"
    return system_prompt, user_text


def load_clean_samples(samples_dir: Path) -> list[dict[str, Any]]:
    raw = json.loads((samples_dir / "samples.json").read_text(encoding="utf-8"))
    items = raw.get("samples", []) if isinstance(raw, dict) else raw
    images_dir = samples_dir / "images"
    seen_ids: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for s in items:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or "").strip()
        if not sid or sid in seen_ids:
            continue
        gt = s.get("ground_truth")
        if not isinstance(gt, dict) or not gt:
            continue
        img_file = str(s.get("image_file") or "").strip()
        img_path = images_dir / Path(img_file).name if img_file else Path("")
        if not img_file or not img_path.exists():
            continue
        seen_ids.add(sid)
        system_prompt, user_text = build_aligned_prompts(s)
        cleaned.append(
            {
                "id": sid,
                "game_id": str(s.get("game_id") or "general").strip(),
                "game_name": str(s.get("game_name") or s.get("game_id") or "general").strip(),
                "scene_type": str(s.get("scene_type") or "other").strip(),
                "image_path": str(img_path),
                "ground_truth_hints": str(s.get("ground_truth_hints") or "").strip(),
                "ground_truth": gt,
                "system_prompt": system_prompt,
                "user_text": user_text,
                "assistant_json": json.dumps(gt, ensure_ascii=False),
            }
        )
    return cleaned


def resync_lora_jsonl(samples_dir: Path, records: list[dict[str, Any]]) -> Path:
    """Re-export a clean, deduplicated lora_dataset.jsonl matching samples.json 1:1."""
    out_path = samples_dir / "lora_dataset.jsonl"
    lines: list[str] = []
    for r in records:
        rec = {
            "id": r["id"],
            "game_id": r["game_id"],
            "game_name": r["game_name"],
            "scene_type": r["scene_type"],
            "images": [r["image_path"]],
            "messages": [
                {"role": "system", "content": r["system_prompt"]},
                {"role": "user", "content": f"<image>\n{r['user_text']}"},
                {"role": "assistant", "content": r["assistant_json"]},
            ],
        }
        lines.append(json.dumps(rec, ensure_ascii=False))
    out_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return out_path


def stratified_split(
    records: list[dict[str, Any]],
    *,
    val_ratio: float = 0.10,
    seed: int = 42,
    minority_oversample: int = 3,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Stratify by (game_id, scene_type), hold out clean val set, then oversample minority games in train ONLY."""
    rng = random.Random(seed)
    buckets: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for r in records:
        buckets[f"{r['game_id']}::{r['scene_type']}"].append(r)

    train_base: list[dict[str, Any]] = []
    val_set: list[dict[str, Any]] = []
    for key in sorted(buckets.keys()):
        group = list(buckets[key])
        rng.shuffle(group)
        if len(group) >= 4:
            n_val = max(1, int(round(len(group) * val_ratio)))
            val_set.extend(group[:n_val])
            train_base.extend(group[n_val:])
        elif len(group) == 3 and not key.startswith("wow"):
            # Ensure small minority buckets like nte:combat also get 1 validation sample
            val_set.append(group[0])
            train_base.extend(group[1:])
        else:
            train_base.extend(group)

    # Compute per-game counts in train_base and oversample minority games (e.g. NTE) up to factor
    game_counts = collections.Counter(r["game_id"] for r in train_base)
    max_game_cnt = max(game_counts.values()) if game_counts else 0
    train_final: list[dict[str, Any]] = []
    oversample_factors: dict[str, int] = {}
    for r in train_base:
        gid = r["game_id"]
        cnt = game_counts[gid]
        if minority_oversample > 1 and cnt > 0 and cnt * 2 < max_game_cnt:
            factor = min(minority_oversample, max(1, int(round(max_game_cnt / float(cnt * 2.5)))))
            factor = max(2, min(minority_oversample, factor))
        else:
            factor = 1
        oversample_factors[gid] = factor
        for copy_idx in range(factor):
            item = dict(r)
            item["_copy_idx"] = copy_idx
            train_final.append(item)

    rng.shuffle(train_final)
    rng.shuffle(val_set)

    summary = {
        "total_clean": len(records),
        "train_unique": len(train_base),
        "train_with_oversample": len(train_final),
        "val_count": len(val_set),
        "seed": seed,
        "val_ratio": val_ratio,
        "oversample_factors": oversample_factors,
        "train_by_game_unique": dict(collections.Counter(r["game_id"] for r in train_base)),
        "train_by_game_effective": dict(collections.Counter(r["game_id"] for r in train_final)),
        "val_by_game": dict(collections.Counter(r["game_id"] for r in val_set)),
        "val_by_scene": dict(collections.Counter(f"{r['game_id']}:{r['scene_type']}" for r in val_set)),
    }
    return train_final, val_set, summary


def prepare_splits(
    samples_dir: Path,
    out_dir: Path,
    *,
    val_ratio: float = 0.10,
    seed: int = 42,
    minority_oversample: int = 3,
    sync_jsonl: bool = True,
) -> dict[str, Any]:
    records = load_clean_samples(samples_dir)
    if sync_jsonl:
        resync_lora_jsonl(samples_dir, records)
    train_items, val_items, summary = stratified_split(
        records,
        val_ratio=val_ratio,
        seed=seed,
        minority_oversample=minority_oversample,
    )
    splits_dir = out_dir / "splits"
    splits_dir.mkdir(parents=True, exist_ok=True)
    (splits_dir / "train.json").write_text(json.dumps(train_items, ensure_ascii=False, indent=2), encoding="utf-8")
    (splits_dir / "val.json").write_text(json.dumps(val_items, ensure_ascii=False, indent=2), encoding="utf-8")
    (splits_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build clean aligned Stage C train/val splits from Stage B samples.")
    parser.add_argument("--samples-dir", type=str, default="")
    parser.add_argument("--out-dir", type=str, default=r"C:\Users\zero0\GeminiPetTraining\runs\v1")
    parser.add_argument("--val-ratio", type=float, default=0.10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--minority-oversample", type=int, default=3)
    args = parser.parse_args()

    sdir = resolve_samples_dir(args.samples_dir or None)
    odir = Path(args.out_dir).expanduser().resolve()
    info = prepare_splits(
        sdir,
        odir,
        val_ratio=args.val_ratio,
        seed=args.seed,
        minority_oversample=args.minority_oversample,
        sync_jsonl=True,
    )
    print(json.dumps(info, ensure_ascii=False, indent=2))
