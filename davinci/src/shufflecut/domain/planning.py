"""Composition of chunk planning, scheduling, validation and audit digests."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Iterable, Sequence

from .chunking import plan_chunks
from .models import (
    ClipChunk,
    EditPlan,
    PlanConfig,
    PlanSummary,
    ProjectContext,
    SourceClipSnapshot,
)
from .scheduling import constrained_shuffle, feasibility_margin
from .validation import validate_order


def create_source_fingerprint(
    context: ProjectContext, sources: Sequence[SourceClipSnapshot]
) -> str:
    payload = {
        "project_id": context.project_id,
        "source_ref": context.source_ref,
        "target_timeline_id": context.target_timeline_id,
        "target_timeline_fingerprint": context.target_timeline_fingerprint,
        "timeline_fps": [context.timeline_fps.numerator, context.timeline_fps.denominator],
        "sources": sorted(
            (
                source.source_id,
                source.parent_id,
                source.source_range.start,
                source.source_range.end_exclusive,
                source.source_fps.numerator,
                source.source_fps.denominator,
                source.is_offline,
            )
            for source in sources
        ),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _estimate_timeline_frames(context: ProjectContext, chunks: Iterable[ClipChunk]) -> int:
    total = 0
    for item in chunks:
        duration = item.duration_frames
        source_rate = item.source_fps.fraction
        value = duration * context.timeline_fps.fraction / source_rate
        total += (2 * value.numerator + value.denominator) // (2 * value.denominator)
    return total


def _plan_digest(
    context: ProjectContext, ordered: Sequence[ClipChunk], fingerprint: str
) -> str:
    payload = {
        "project_id": context.project_id,
        "seed": context.random_seed,
        "source_fingerprint": fingerprint,
        "ordered": [
            {
                "chunk_id": chunk.chunk_id,
                "parent_id": chunk.parent_id,
                "start": chunk.source_range.start,
                "end_exclusive": chunk.source_range.end_exclusive,
            }
            for chunk in ordered
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def create_edit_plan(
    context: ProjectContext,
    sources: Sequence[SourceClipSnapshot],
    config: PlanConfig | None = None,
) -> EditPlan:
    selected_config = config or PlanConfig()
    chunk_result = plan_chunks(sources, selected_config)
    if len(chunk_result.chunks) > selected_config.maximum_output_items:
        counts = Counter(chunk.parent_id for chunk in chunk_result.chunks)
        contributors = ", ".join(
            "%s (%d)" % item for item in counts.most_common(3)
        )
        raise ValueError(
            "Kế hoạch có %d đoạn, vượt giới hạn an toàn %d. "
            "Nguồn tạo nhiều đoạn nhất: %s."
            % (
                len(chunk_result.chunks),
                selected_config.maximum_output_items,
                contributors or "không xác định",
            )
        )
    ordered = constrained_shuffle(
        chunk_result.chunks,
        context.random_seed,
        selected_config.candidate_schedules,
    )
    validate_order(chunk_result.chunks, ordered)
    counts = Counter(chunk.parent_id for chunk in ordered)
    largest = max(counts.values(), default=0)
    margin = feasibility_margin(ordered)
    fingerprint = create_source_fingerprint(context, sources)
    summary = PlanSummary(
        source_count=len(sources),
        rejected_count=len(chunk_result.rejected),
        output_count=len(ordered),
        split_parent_count=chunk_result.split_parent_count,
        estimated_timeline_frames=_estimate_timeline_frames(context, ordered),
        largest_parent_count=largest,
        feasibility_margin=margin,
    )
    digest = _plan_digest(context, ordered, fingerprint)
    return EditPlan(
        context=context,
        source_snapshots=tuple(sources),
        rejected_sources=chunk_result.rejected,
        all_chunks=chunk_result.chunks,
        ordered_chunks=ordered,
        warnings=chunk_result.warnings,
        summary=summary,
        source_fingerprint=fingerprint,
        plan_digest=digest,
        ready_to_apply=bool(ordered),
        metadata={"planner_version": "1"},
    )

