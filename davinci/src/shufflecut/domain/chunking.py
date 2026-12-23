"""Trim-first, post-trim filtering and frame-exact chunk allocation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

from .models import (
    ChunkKind,
    ClipChunk,
    FrameRange,
    PlanConfig,
    PlanWarning,
    RejectedSource,
    SourceClipSnapshot,
)


@dataclass
class _SourcePlan:
    source: SourceClipSnapshot
    usable_range: FrameRange
    current_k: int
    maximum_k: int
    was_split: bool


@dataclass(frozen=True)
class ChunkPlanningResult:
    chunks: Tuple[ClipChunk, ...]
    rejected: Tuple[RejectedSource, ...]
    warnings: Tuple[PlanWarning, ...]
    split_parent_count: int


class ChunkPlanningError(ValueError):
    pass


def _ceil_div(numerator: int, denominator: int) -> int:
    return -(-numerator // denominator)


def _build_source_plan(
    source: SourceClipSnapshot, config: PlanConfig
) -> Tuple[_SourcePlan | None, RejectedSource | None]:
    rate = source.source_fps
    trim = rate.frames_for_seconds(config.trim_seconds)
    minimum_kept = rate.frames_for_seconds(config.minimum_post_trim_seconds)
    minimum_chunk = rate.frames_for_seconds(config.minimum_chunk_seconds)
    maximum_chunk = rate.frames_for_seconds(config.maximum_chunk_seconds)

    start = source.source_range.start + trim
    end = source.source_range.end_exclusive - trim
    if end <= start:
        return None, RejectedSource(
            source.source_id,
            source.parent_id,
            source.display_name,
            "INSUFFICIENT_TRIM_HANDLES",
            "Clip không còn frame hợp lệ sau khi trim hai đầu.",
        )
    usable = FrameRange(start, end)
    if usable.length < minimum_kept:
        return None, RejectedSource(
            source.source_id,
            source.parent_id,
            source.display_name,
            "POST_TRIM_TOO_SHORT",
            "Thời lượng sau trim ngắn hơn %s giây." % config.minimum_post_trim_seconds,
        )

    if usable.length < maximum_chunk:
        current_k = 1
        maximum_k = 1
        was_split = False
    elif usable.length == maximum_chunk:
        current_k = 2
        maximum_k = 2
        was_split = True
    else:
        current_k = _ceil_div(usable.length, maximum_chunk)
        maximum_k = usable.length // minimum_chunk
        was_split = True
        if current_k > maximum_k:
            raise ChunkPlanningError(
                "No valid 10-20 second chunking for source %s" % source.source_id
            )
    return _SourcePlan(source, usable, current_k, maximum_k, was_split), None


def _counts_by_parent(plans: Sequence[_SourcePlan]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for plan in plans:
        counts[plan.source.parent_id] = counts.get(plan.source.parent_id, 0) + plan.current_k
    return counts


def _rebalance_for_adjacency(plans: List[_SourcePlan]) -> List[PlanWarning]:
    warnings: List[PlanWarning] = []
    while True:
        counts = _counts_by_parent(plans)
        if not counts:
            return warnings
        dominant, dominant_count = max(counts.items(), key=lambda pair: (pair[1], pair[0]))
        total = sum(counts.values())
        if dominant_count <= total - dominant_count + 1:
            return warnings
        candidates = [
            plan
            for plan in plans
            if plan.source.parent_id != dominant and plan.current_k < plan.maximum_k
        ]
        if not candidates:
            raise ChunkPlanningError(
                "ADJACENCY_IMPOSSIBLE: parent %s has %d chunks but only %d separators"
                % (dominant, dominant_count, total - dominant_count)
            )
        selected = max(
            candidates,
            key=lambda plan: (
                plan.usable_range.length / plan.current_k,
                plan.maximum_k - plan.current_k,
                plan.source.source_id,
            ),
        )
        selected.current_k += 1
        selected.was_split = True
        warnings.append(
            PlanWarning(
                code="CHUNK_COUNT_REBALANCED",
                source_id=selected.source.source_id,
                message="Tăng số đoạn để tạo đủ khoảng cách cho parent trội.",
            )
        )


def _allocate_chunks(plan: _SourcePlan) -> List[ClipChunk]:
    base, remainder = divmod(plan.usable_range.length, plan.current_k)
    cursor = plan.usable_range.start
    chunks: List[ClipChunk] = []
    for index in range(plan.current_k):
        size = base + (1 if index < remainder else 0)
        chunk_range = FrameRange(cursor, cursor + size)
        identity = "%s|%s|%d|%d" % (
            plan.source.source_id,
            plan.source.parent_id,
            chunk_range.start,
            chunk_range.end_exclusive,
        )
        chunk_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
        chunks.append(
            ClipChunk(
                chunk_id=chunk_id,
                source_id=plan.source.source_id,
                parent_id=plan.source.parent_id,
                source_name=plan.source.display_name,
                chunk_index=index,
                source_range=chunk_range,
                source_fps=plan.source.source_fps,
                has_video=plan.source.has_video,
                has_audio=plan.source.has_audio,
                kind=ChunkKind.SPLIT if plan.was_split else ChunkKind.UNSPLIT,
                media_pool_item_ref=plan.source.media_pool_item_ref,
            )
        )
        cursor = chunk_range.end_exclusive
    if cursor != plan.usable_range.end_exclusive:
        raise AssertionError("Chunk allocation did not cover the complete usable range")
    if chunks and max(chunk.duration_frames for chunk in chunks) - min(
        chunk.duration_frames for chunk in chunks
    ) > 1:
        raise AssertionError("Chunk allocation differs by more than one frame")
    return chunks


def plan_chunks(
    sources: Iterable[SourceClipSnapshot], config: PlanConfig
) -> ChunkPlanningResult:
    plans: List[_SourcePlan] = []
    rejected: List[RejectedSource] = []
    warnings: List[PlanWarning] = []
    for source in sources:
        if source.is_offline:
            rejected.append(
                RejectedSource(
                    source.source_id,
                    source.parent_id,
                    source.display_name,
                    "MEDIA_OFFLINE",
                    "Media đang offline.",
                )
            )
            continue
        if not source.has_video:
            typed_warning = next(
                (
                    (code, message.strip())
                    for warning in source.warnings
                    for code, separator, message in (warning.partition(":"),)
                    if separator
                    and code in {"STILL_IMAGE", "UNSUPPORTED_GENERATED_ITEM"}
                ),
                None,
            )
            metadata_error = next(
                (
                    warning.partition(":")[2].strip()
                    for warning in source.warnings
                    if warning.startswith("METADATA_ERROR:")
                ),
                "",
            )
            rejected.append(
                RejectedSource(
                    source.source_id,
                    source.parent_id,
                    source.display_name,
                    (
                        typed_warning[0]
                        if typed_warning is not None
                        else "METADATA_ERROR" if metadata_error else "NO_VIDEO_STREAM"
                    ),
                    (
                        typed_warning[1]
                        if typed_warning is not None
                        else metadata_error or "Item không có video stream."
                    ),
                )
            )
            continue
        plan, rejection = _build_source_plan(source, config)
        if rejection is not None:
            rejected.append(rejection)
        elif plan is not None:
            plans.append(plan)
            warnings.extend(
                PlanWarning("SOURCE_WARNING", warning, source.source_id)
                for warning in source.warnings
            )

    if not plans:
        return ChunkPlanningResult((), tuple(rejected), tuple(warnings), 0)
    warnings.extend(_rebalance_for_adjacency(plans))
    chunks = [chunk for plan in plans for chunk in _allocate_chunks(plan)]
    split_parents = {plan.source.parent_id for plan in plans if plan.was_split}
    return ChunkPlanningResult(
        chunks=tuple(chunks),
        rejected=tuple(rejected),
        warnings=tuple(warnings),
        split_parent_count=len(split_parents),
    )

