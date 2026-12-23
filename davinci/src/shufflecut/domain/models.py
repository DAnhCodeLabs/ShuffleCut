"""Immutable domain models used by planning and integration boundaries."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from typing import Any, Mapping, Optional, Tuple


class ChunkKind(str, Enum):
    UNSPLIT = "unsplit"
    SPLIT = "split"


@dataclass(frozen=True)
class RationalFrameRate:
    numerator: int
    denominator: int
    nominal_fps: int
    drop_frame: bool = False
    source_text: str = ""

    def __post_init__(self) -> None:
        if self.numerator <= 0 or self.denominator <= 0:
            raise ValueError("Frame rate numerator and denominator must be positive")
        if self.nominal_fps <= 0:
            raise ValueError("Nominal FPS must be positive")
        reduced = Fraction(self.numerator, self.denominator)
        object.__setattr__(self, "numerator", reduced.numerator)
        object.__setattr__(self, "denominator", reduced.denominator)

    @property
    def fraction(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)

    def frames_for_seconds(self, seconds: int) -> int:
        if seconds < 0:
            raise ValueError("Seconds cannot be negative")
        value = self.fraction * seconds
        return (2 * value.numerator + value.denominator) // (2 * value.denominator)


@dataclass(frozen=True)
class FrameRange:
    start: int
    end_exclusive: int

    def __post_init__(self) -> None:
        if self.start < 0:
            raise ValueError("Frame range start cannot be negative")
        if self.end_exclusive <= self.start:
            raise ValueError("Frame range must contain at least one frame")

    @property
    def length(self) -> int:
        return self.end_exclusive - self.start


@dataclass(frozen=True)
class SourceClipSnapshot:
    source_id: str
    parent_id: str
    display_name: str
    source_range: FrameRange
    source_fps: RationalFrameRate
    has_video: bool
    has_audio: bool
    media_pool_item_ref: Any = field(compare=False, repr=False)
    file_path: Optional[str] = None
    start_timecode: Optional[str] = None
    audio_channels: Optional[int] = None
    is_offline: bool = False
    warnings: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ClipChunk:
    chunk_id: str
    source_id: str
    parent_id: str
    source_name: str
    chunk_index: int
    source_range: FrameRange
    source_fps: RationalFrameRate
    has_video: bool
    has_audio: bool
    kind: ChunkKind
    media_pool_item_ref: Any = field(compare=False, repr=False)

    @property
    def duration_frames(self) -> int:
        return self.source_range.length

    @property
    def duration_seconds(self) -> Fraction:
        return Fraction(self.duration_frames, 1) / self.source_fps.fraction

    @property
    def api_start_frame(self) -> int:
        return self.source_range.start

    @property
    def api_end_frame_inclusive(self) -> int:
        return self.source_range.end_exclusive - 1


@dataclass(frozen=True)
class RejectedSource:
    source_id: str
    parent_id: str
    display_name: str
    reason_code: str
    message: str


@dataclass(frozen=True)
class PlanWarning:
    code: str
    message: str
    source_id: Optional[str] = None


@dataclass(frozen=True)
class ProjectContext:
    run_id: str
    resolve_version: str
    project_id: str
    project_name: str
    timeline_fps: RationalFrameRate
    timeline_start_timecode: str
    timeline_start_frame: int
    audio_sample_rate: int
    source_ref: str
    random_seed: int
    target_timeline_id: str = ""
    target_timeline_name: str = ""
    target_timeline_fingerprint: str = ""


@dataclass(frozen=True)
class PlanSummary:
    source_count: int
    rejected_count: int
    output_count: int
    split_parent_count: int
    estimated_timeline_frames: int
    largest_parent_count: int
    feasibility_margin: int


@dataclass(frozen=True)
class EditPlan:
    context: ProjectContext
    source_snapshots: Tuple[SourceClipSnapshot, ...]
    rejected_sources: Tuple[RejectedSource, ...]
    all_chunks: Tuple[ClipChunk, ...]
    ordered_chunks: Tuple[ClipChunk, ...]
    warnings: Tuple[PlanWarning, ...]
    summary: PlanSummary
    source_fingerprint: str
    plan_digest: str
    ready_to_apply: bool
    metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PlanConfig:
    trim_seconds: int = 1
    minimum_post_trim_seconds: int = 5
    minimum_chunk_seconds: int = 10
    maximum_chunk_seconds: int = 20
    candidate_schedules: int = 16
    maximum_output_items: int = 2000

    def __post_init__(self) -> None:
        if self.trim_seconds < 0:
            raise ValueError("Trim seconds cannot be negative")
        if self.minimum_post_trim_seconds <= 0:
            raise ValueError("Minimum post-trim duration must be positive")
        if self.minimum_chunk_seconds <= 0:
            raise ValueError("Minimum chunk duration must be positive")
        if self.maximum_chunk_seconds < self.minimum_chunk_seconds:
            raise ValueError("Maximum chunk duration must be >= minimum")
        if self.candidate_schedules <= 0:
            raise ValueError("Candidate schedule count must be positive")
        if self.maximum_output_items <= 0:
            raise ValueError("Maximum output item count must be positive")

