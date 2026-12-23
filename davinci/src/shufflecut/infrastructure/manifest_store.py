"""Serialize plans without leaking native Resolve object references."""

from __future__ import annotations

import json
from pathlib import Path

from shufflecut.domain.models import EditPlan

from .paths import app_data_dir

MAX_MANIFESTS = 20


class ManifestStore:
    def __init__(self, directory: Path | None = None) -> None:
        self._directory = directory or (app_data_dir() / "manifests")

    def save(self, plan: EditPlan) -> Path:
        self._directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "run_id": plan.context.run_id,
            "project_id": plan.context.project_id,
            "project_name": plan.context.project_name,
            "source_ref": plan.context.source_ref,
            "target_timeline_id": plan.context.target_timeline_id,
            "target_timeline_name": plan.context.target_timeline_name,
            "target_timeline_fingerprint": plan.context.target_timeline_fingerprint,
            "seed": plan.context.random_seed,
            "source_fingerprint": plan.source_fingerprint,
            "plan_digest": plan.plan_digest,
            "ready_to_apply": plan.ready_to_apply,
            "summary": {
                "source_count": plan.summary.source_count,
                "rejected_count": plan.summary.rejected_count,
                "output_count": plan.summary.output_count,
                "estimated_timeline_frames": plan.summary.estimated_timeline_frames,
                "feasibility_margin": plan.summary.feasibility_margin,
            },
            "rejected": [
                {
                    "source_id": item.source_id,
                    "name": item.display_name,
                    "reason_code": item.reason_code,
                    "message": item.message,
                }
                for item in plan.rejected_sources
            ],
            "ordered_chunks": [
                {
                    "order": index,
                    "chunk_id": chunk.chunk_id,
                    "source_id": chunk.source_id,
                    "parent_id": chunk.parent_id,
                    "source_name": chunk.source_name,
                    "chunk_index": chunk.chunk_index,
                    "start_frame": chunk.source_range.start,
                    "end_frame_exclusive": chunk.source_range.end_exclusive,
                    "duration_frames": chunk.duration_frames,
                }
                for index, chunk in enumerate(plan.ordered_chunks, 1)
            ],
        }
        path = self._directory / (plan.context.run_id + ".json")
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(path)
        self._prune(keep=path)
        return path

    def _prune(self, keep: Path) -> None:
        older = sorted(
            (item for item in self._directory.glob("*.json") if item != keep),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for item in older[MAX_MANIFESTS - 1 :]:
            item.unlink(missing_ok=True)

