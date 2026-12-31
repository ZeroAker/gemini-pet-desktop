"""Disk-backed WoW ROI profile store and legacy golden sample store (migrated by game_samples.py).

Public API: WowProfileStore, WowGoldenSampleStore.
Invariant: Stores files only inside the external workspace directory passed at init time.
"""
from __future__ import annotations

import base64
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any

from vision.wow.vision_profile import (
    get_default_wow_profile,
    sanitize_wow_profile,
    sanitize_wow_structured_state,
)

logger = logging.getLogger("vision.wow")

class WowProfileStore:
    """Manages local wow_vision_profile.json in Documents\\GeminiPetWorkspace with mtime hot-reload."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.profile_path = workspace_dir / "wow_vision_profile.json"
        self._mtime: float = -1.0
        self._cache: dict[str, Any] = get_default_wow_profile()
        self.load(force=True)

    def load(self, force: bool = False) -> dict[str, Any]:
        try:
            if not self.profile_path.exists():
                self.workspace_dir.mkdir(parents=True, exist_ok=True)
                default_data = get_default_wow_profile()
                self.profile_path.write_text(
                    json.dumps(default_data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                self._cache = default_data
                self._mtime = self.profile_path.stat().st_mtime
                return dict(self._cache)

            mtime = self.profile_path.stat().st_mtime
            if not force and mtime == self._mtime:
                return dict(self._cache)

            parsed = json.loads(self.profile_path.read_text(encoding="utf-8"))
            self._cache = sanitize_wow_profile(parsed)
            self._mtime = mtime
            return dict(self._cache)
        except Exception as exc:
            logger.warning("Failed to load WoW profile %s: %s", self.profile_path, exc)
            return dict(self._cache)

    def save(self, raw_data: Any) -> dict[str, Any]:
        cleaned = sanitize_wow_profile(raw_data)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.profile_path.write_text(
            json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._cache = cleaned
        try:
            self._mtime = self.profile_path.stat().st_mtime
        except OSError:
            self._mtime = time.time()
        return dict(cleaned)


class WowGoldenSampleStore:
    """Manages corrected WoW golden examples (few-shot injection + LoRA JSONL export) locally."""

    def __init__(self, workspace_dir: Path) -> None:
        self.samples_dir = workspace_dir / "wow_golden_samples"
        self.index_path = self.samples_dir / "samples.json"
        self.dataset_path = self.samples_dir / "wow_dataset.jsonl"
        self._samples: list[dict[str, Any]] = []
        self._load_index()

    def _load_index(self) -> None:
        if not self.index_path.exists():
            self._samples = []
            return
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8"))
            self._samples = [s for s in raw if isinstance(s, dict) and s.get("id")] if isinstance(raw, list) else []
        except Exception as exc:
            logger.warning("Failed to read WoW golden samples index: %s", exc)
            self._samples = []

    def _persist(self) -> None:
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps(self._samples, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._export_lora_jsonl()

    def _export_lora_jsonl(self) -> None:
        lines: list[str] = []
        for s in self._samples:
            img_file = str(s.get("image_file") or "")
            img_path = self.samples_dir / img_file
            if not img_file or not img_path.exists():
                continue
            ver = str(s.get("wow_version") or "forever")
            gt = sanitize_wow_structured_state(s.get("ground_truth"))
            record = {
                "id": s["id"],
                "wow_version": ver,
                "images": [str(img_path)],
                "messages": [
                    {
                        "role": "user",
                        "content": f"<image>\nAnalyze this World of Warcraft ({ver}) frame using the [PLAYER], [TARGET], [ZONE], [DPS] labels and output strict JSON.",
                    },
                    {
                        "role": "assistant",
                        "content": json.dumps(gt, ensure_ascii=False),
                    },
                ],
            }
            lines.append(json.dumps(record, ensure_ascii=False))
        self.dataset_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    def list_samples(self) -> list[dict[str, Any]]:
        self._load_index()
        return list(reversed(self._samples))

    def get_sample_image_bytes(self, sample_id: str) -> bytes | None:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", sample_id or "")
        if not safe_id:
            return None
        for s in self._samples:
            if s.get("id") == safe_id:
                p = self.samples_dir / str(s.get("image_file") or "")
                if p.exists():
                    return p.read_bytes()
        return None

    def save_sample(
        self,
        *,
        jpeg_bytes: bytes,
        wow_version: str,
        ground_truth: dict[str, Any],
        pinned: bool = True,
        note: str = "",
        sample_id: str | None = None,
    ) -> dict[str, Any]:
        self._load_index()
        ver = "retail" if wow_version == "retail" else "forever"
        gt = sanitize_wow_structured_state(ground_truth)
        self.samples_dir.mkdir(parents=True, exist_ok=True)

        # Compress image cleanly for fast few-shot injection (max 1024px wide)
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("Invalid JPEG bytes for golden sample")
        h, w = img.shape[:2]
        if w > 1024:
            nh = max(64, int(round(h * (1024.0 / w))))
            img = cv2.resize(img, (1024, nh), interpolation=cv2.INTER_AREA)
        ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok:
            raise ValueError("Failed to encode golden sample JPEG")

        sid = re.sub(r"[^a-zA-Z0-9_-]", "", sample_id or "") or f"wow_{ver}_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        img_name = f"{sid}.jpg"
        (self.samples_dir / img_name).write_bytes(enc.tobytes())

        entry = {
            "id": sid,
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "wow_version": ver,
            "pinned": bool(pinned),
            "note": str(note or "").strip()[:120],
            "image_file": img_name,
            "ground_truth": gt,
        }

        replaced = False
        for idx, existing in enumerate(self._samples):
            if existing.get("id") == sid:
                self._samples[idx] = entry
                replaced = True
                break
        if not replaced:
            self._samples.append(entry)
        self._persist()
        return entry

    def toggle_pin(self, sample_id: str, pinned: bool) -> dict[str, Any] | None:
        self._load_index()
        for s in self._samples:
            if s.get("id") == sample_id:
                s["pinned"] = bool(pinned)
                self._persist()
                return s
        return None

    def delete_sample(self, sample_id: str) -> bool:
        self._load_index()
        target = None
        remaining: list[dict[str, Any]] = []
        for s in self._samples:
            if s.get("id") == sample_id:
                target = s
            else:
                remaining.append(s)
        if target is None:
            return False
        img_path = self.samples_dir / str(target.get("image_file") or "")
        try:
            if img_path.exists():
                img_path.unlink()
        except OSError:
            pass
        self._samples = remaining
        self._persist()
        return True

    def select_few_shot(self, wow_version: str, max_count: int = 2) -> list[dict[str, Any]]:
        if max_count <= 0:
            return []
        self._load_index()
        same_ver = [s for s in self._samples if s.get("wow_version") == wow_version]
        pool = same_ver if same_ver else list(self._samples)
        if not pool:
            return []

        pinned = [s for s in reversed(pool) if s.get("pinned")]
        unpinned = [s for s in reversed(pool) if not s.get("pinned")]
        ordered = (pinned + unpinned)[:max_count]

        results: list[dict[str, Any]] = []
        for s in ordered:
            img_path = self.samples_dir / str(s.get("image_file") or "")
            if not img_path.exists():
                continue
            try:
                b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                results.append(
                    {
                        "id": s["id"],
                        "wow_version": s.get("wow_version", wow_version),
                        "image_b64": b64,
                        "ground_truth": sanitize_wow_structured_state(s.get("ground_truth")),
                    }
                )
            except OSError:
                continue
        return results
