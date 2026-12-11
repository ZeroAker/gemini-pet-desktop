from __future__ import annotations

from typing import Any


class VisionJobBroker:
    """Unified background cloud-job dispatcher across Stage-A GameAtlas & Stage-B GameSamples."""

    def __init__(self, *, game_atlas: Any, game_samples: Any) -> None:
        self._game_atlas = game_atlas
        self._game_samples = game_samples

    def pop_next_job(self) -> dict[str, Any] | None:
        """Pop the next queued cloud job (prioritizing Stage-A calibration/entity discovery over Stage-B labeling)."""
        job = self._game_atlas.pop_next_job()
        if job is not None:
            return job
        return self._game_samples.pop_next_job()

    def complete_job(self, job_id: str, result: dict[str, Any]) -> dict[str, Any]:
        jid = str(job_id or "").strip()
        if jid.startswith("job_lbl_"):
            return self._game_samples.complete_job(jid, result)
        return self._game_atlas.complete_job(jid, result)
