"""Independent validation of planned chunks and ordering."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import DefaultDict, Iterable, Sequence

from .models import ClipChunk


class PlanValidationError(ValueError):
    pass


def validate_chunk_coverage(chunks: Iterable[ClipChunk]) -> None:
    by_source: DefaultDict[str, list[ClipChunk]] = defaultdict(list)
    for chunk in chunks:
        by_source[chunk.source_id].append(chunk)
    for source_id, source_chunks in by_source.items():
        ordered = sorted(source_chunks, key=lambda item: item.source_range.start)
        for previous, current in zip(ordered, ordered[1:], strict=False):
            if previous.source_range.end_exclusive != current.source_range.start:
                raise PlanValidationError("Gap or overlap in source %s" % source_id)
        durations = [chunk.duration_frames for chunk in ordered]
        if durations and max(durations) - min(durations) > 1:
            raise PlanValidationError("Unbalanced chunk sizes in source %s" % source_id)


def validate_order(all_chunks: Sequence[ClipChunk], ordered: Sequence[ClipChunk]) -> None:
    expected = Counter(chunk.chunk_id for chunk in all_chunks)
    actual = Counter(chunk.chunk_id for chunk in ordered)
    if expected != actual:
        raise PlanValidationError("Ordered plan does not contain every chunk exactly once")
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if previous.parent_id == current.parent_id:
            raise PlanValidationError(
                "Adjacent chunks share parent_id %s" % current.parent_id
            )
    validate_chunk_coverage(all_chunks)

