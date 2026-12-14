from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx

SIDECAR_DIR = Path(__file__).resolve().parent.parent
if str(SIDECAR_DIR) not in sys.path:
    sys.path.insert(0, str(SIDECAR_DIR))

from vision.vlm_client import PROACTIVE_SCHEMA
from vision.wow_vision import WOW_PROACTIVE_SCHEMA

# Strictly Simplified-only Chinese characters (none of these exist in standard Traditional Chinese)
SIMPLIFIED_CHARS = set("视剩务显战斗装备对话击确认状态经验级御伤疗队杀")


def _extract_json(raw_text: str) -> dict[str, Any] | None:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", str(raw_text or ""), flags=re.IGNORECASE).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", cleaned)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _char_bigram_f1(pred: str, ref: str) -> float:
    p = re.sub(r"\s+", "", str(pred or ""))
    r = re.sub(r"\s+", "", str(ref or ""))
    if not p or not r:
        return 0.0
    pb = [p[i : i + 2] for i in range(max(1, len(p) - 1))]
    rb = [r[i : i + 2] for i in range(max(1, len(r) - 1))]
    pset, rset = set(pb), set(rb)
    inter = len(pset & rset)
    if inter == 0:
        return 0.0
    prec = inter / len(pset)
    rec = inter / len(rset)
    return 2 * prec * rec / (prec + rec)


def _keyword_recall(pred_obj: dict[str, Any], gt_obj: dict[str, Any]) -> float:
    gt_kws = [str(k).strip().lower() for k in (gt_obj.get("keywords") or []) if str(k).strip()]
    if not gt_kws:
        return 1.0
    pred_blob = json.dumps(pred_obj, ensure_ascii=False).lower()
    hits = sum(1 for k in gt_kws if k in pred_blob)
    return hits / float(len(gt_kws))


def _has_simplified_chinese(pred_obj: dict[str, Any]) -> bool:
    txt = str(pred_obj.get("summary") or "") + str(pred_obj.get("visual_scene") or "")
    for ev in pred_obj.get("visible_evidence") or []:
        txt += str(ev)
    return any(ch in SIMPLIFIED_CHARS for ch in txt)


def _call_ollama_eval(
    client: httpx.Client,
    ollama_url: str,
    model: str,
    sample: dict[str, Any],
) -> tuple[dict[str, Any] | None, float, str]:
    img_bytes = Path(sample["image_path"]).read_bytes()
    img_b64 = base64.b64encode(img_bytes).decode("ascii")
    schema = WOW_PROACTIVE_SCHEMA if sample["game_id"].startswith("wow") else PROACTIVE_SCHEMA
    payload = {
        "model": model,
        "stream": False,
        "think": False,
        "format": schema,
        "options": {"temperature": 0.0, "num_predict": 512},
        "messages": [
            {"role": "system", "content": sample["system_prompt"]},
            {"role": "user", "content": sample["user_text"], "images": [img_b64]},
        ],
    }
    t0 = time.perf_counter()
    resp = client.post(f"{ollama_url.rstrip('/')}/api/chat", json=payload)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if resp.status_code != 200:
        return None, elapsed_ms, f"HTTP {resp.status_code}: {resp.text[:200]}"
    data = resp.json()
    content = str((data.get("message") or {}).get("content") or "").strip()
    parsed = _extract_json(content)
    if parsed is None:
        return None, elapsed_ms, f"Non-JSON: {content[:160]}"
    return parsed, elapsed_ms, ""


def evaluate_model(
    ollama_url: str,
    model: str,
    val_samples: list[dict[str, Any]],
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    with httpx.Client(timeout=120.0) as client:
        # Warm up model once (not counted in latency)
        if val_samples:
            _call_ollama_eval(client, ollama_url, model, val_samples[0])
        for idx, s in enumerate(val_samples):
            pred, ms, err = _call_ollama_eval(client, ollama_url, model, s)
            gt = s["ground_truth"]
            is_wow = s["game_id"].startswith("wow")
            valid_json = pred is not None
            sc_leak = _has_simplified_chinese(pred) if pred else False
            kw_rec = _keyword_recall(pred, gt) if pred else 0.0
            sum_f1 = _char_bigram_f1(pred.get("summary", ""), gt.get("summary", "")) if pred else 0.0
            vis_f1 = (
                _char_bigram_f1(pred.get("visual_scene", ""), gt.get("visual_scene", ""))
                if (pred and is_wow)
                else (
                    _char_bigram_f1(" ".join(pred.get("visible_evidence") or []), " ".join(gt.get("visible_evidence") or []))
                    if pred
                    else 0.0
                )
            )
            scene_exact = (
                bool(pred and pred.get("scene_mode") == gt.get("scene_mode"))
                if is_wow
                else bool(pred and pred.get("should_react") == gt.get("should_react"))
            )
            results.append(
                {
                    "id": s["id"],
                    "game_id": s["game_id"],
                    "scene_type": s["scene_type"],
                    "valid_json": valid_json,
                    "sc_leak": sc_leak,
                    "kw_recall": round(kw_rec, 4),
                    "summary_f1": round(sum_f1, 4),
                    "visual_f1": round(vis_f1, 4),
                    "scene_exact": scene_exact,
                    "latency_ms": round(ms, 1),
                    "error": err,
                    "pred": pred,
                    "gt_summary": gt.get("summary", ""),
                    "gt_visual": gt.get("visual_scene", "") if is_wow else " | ".join(gt.get("visible_evidence") or []),
                }
            )
            print(
                f"  [{model}] {idx+1:02d}/{len(val_samples)} {s['id']} ({s['game_id']}:{s['scene_type']}) "
                f"json={valid_json} sumF1={sum_f1:.3f} visF1={vis_f1:.3f} kw={kw_rec:.2f} {ms:.0f}ms"
            )

    def agg(subset: list[dict[str, Any]]) -> dict[str, Any]:
        if not subset:
            return {"n": 0}
        n = len(subset)
        return {
            "n": n,
            "json_valid_pct": round(100.0 * sum(r["valid_json"] for r in subset) / n, 1),
            "sc_leak_pct": round(100.0 * sum(r["sc_leak"] for r in subset) / n, 1),
            "kw_recall_pct": round(100.0 * sum(r["kw_recall"] for r in subset) / n, 1),
            "summary_f1_pct": round(100.0 * sum(r["summary_f1"] for r in subset) / n, 1),
            "visual_f1_pct": round(100.0 * sum(r["visual_f1"] for r in subset) / n, 1),
            "scene_exact_pct": round(100.0 * sum(r["scene_exact"] for r in subset) / n, 1),
            "avg_latency_ms": round(sum(r["latency_ms"] for r in subset) / n, 1),
        }

    return {
        "model": model,
        "overall": agg(results),
        "wow": agg([r for r in results if r["game_id"].startswith("wow")]),
        "nte": agg([r for r in results if r["game_id"] == "nte"]),
        "items": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="A/B benchmark baseline vs fine-tuned Ollama model on held-out val set.")
    parser.add_argument("--val-json", type=str, required=True)
    parser.add_argument("--baseline", type=str, default="qwen3.5:9b")
    parser.add_argument("--candidate", type=str, default="qwen3.5-pet:v1")
    parser.add_argument("--ollama-url", type=str, default="http://127.0.0.1:11434")
    parser.add_argument("--out-report", type=str, default="")
    args = parser.parse_args()

    val_samples = json.loads(Path(args.val_json).read_text(encoding="utf-8"))
    print(f"Running A/B eval on {len(val_samples)} held-out validation samples...")
    base_res = evaluate_model(args.ollama_url, args.baseline, val_samples)
    cand_res = evaluate_model(args.ollama_url, args.candidate, val_samples)

    report = {
        "baseline": base_res,
        "candidate": cand_res,
    }
    if args.out_report:
        out_p = Path(args.out_report)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n================ A/B SUMMARY ================")
    for bucket in ("overall", "wow", "nte"):
        b = base_res[bucket]
        c = cand_res[bucket]
        if not b.get("n"):
            continue
        print(f"\n[{bucket.upper()} (n={b['n']})]")
        for k in ("json_valid_pct", "sc_leak_pct", "kw_recall_pct", "summary_f1_pct", "visual_f1_pct", "scene_exact_pct", "avg_latency_ms"):
            delta = round(c[k] - b[k], 1)
            sign = "+" if delta > 0 else ""
            print(f"  {k:18s}: base={b[k]:6.1f}  ->  v1={c[k]:6.1f}  ({sign}{delta})")


if __name__ == "__main__":
    main()
