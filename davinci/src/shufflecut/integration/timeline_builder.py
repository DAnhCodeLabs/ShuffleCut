"""Constructive timeline builder and independent post-build validation."""

from __future__ import annotations

import logging
from contextlib import suppress
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Optional, Sequence

from shufflecut.application.contracts import BuildResult, CancelCheck, ProgressCallback
from shufflecut.domain.models import ClipChunk, EditPlan

from .errors import (
    BuildCancelledError,
    BuildValidationError,
    NoProjectError,
    ResolveIntegrationError,
)
from .resolve_context import (
    as_list,
    find_timeline,
    stable_id,
    timeline_fingerprint,
    timeline_items,
)

logger = logging.getLogger(__name__)

_SUBFRAME_EPSILON = 1e-3


def _round_half_up(value: Fraction) -> int:
    return (2 * value.numerator + value.denominator) // (2 * value.denominator)


def _scaled_frame_candidates(
    frame: int,
    source_fps: Fraction,
    timeline_fps: Fraction,
) -> set[int]:
    scaled = Fraction(frame, 1) * timeline_fps / source_fps
    floor_value = scaled.numerator // scaled.denominator
    return {floor_value, floor_value + 1, _round_half_up(scaled)}


def _readback_matches(
    actual: int,
    candidates: set[int],
    tolerance: int = 1,
) -> bool:
    return any(abs(actual - candidate) <= tolerance for candidate in candidates)


def _source_boundary_tolerance(
    source_fps: Fraction,
    timeline_fps: Fraction,
) -> int:
    """Express one timeline-frame of conform quantization in source frames."""
    source_frames_per_timeline_frame = source_fps / timeline_fps
    return max(
        1,
        -(
            -source_frames_per_timeline_frame.numerator
            // source_frames_per_timeline_frame.denominator
        ),
    )


def _duration_bounds(
    expected: Fraction,
    allow_endpoint_loss: bool = True,
) -> tuple[int, int, int, int]:
    """Return Resolve-safe duration bounds derived from exact rate conversion.

    Resolve quantizes source boundaries into the timeline timebase and may expose
    duration as the distance between the first and last timeline positions. The
    lower bound therefore includes the one-frame endpoint convention observed in
    Resolve 21, while still rejecting discrepancies larger than conform rounding.
    """
    floor_value = expected.numerator // expected.denominator
    ceil_value = -(-expected.numerator // expected.denominator)
    minimum = floor_value - 1 if allow_endpoint_loss else floor_value
    return max(1, minimum), max(1, ceil_value), floor_value, ceil_value


def _media_id(item: Any) -> str:
    for method_name in ("GetMediaId", "GetUniqueId"):
        method = getattr(item, method_name, None)
        if callable(method):
            value = method()
            if value:
                return str(value)
    return ""


@dataclass(frozen=True)
class _TimelineItemRecord:
    start: float
    end: float
    duration: float
    subframe_precision: bool
    source_start: int
    source_end_inclusive: int
    media_id: str


class ResolveTimelineBuilder:
    def __init__(self, resolve: Any) -> None:
        self._resolve = resolve

    def _project(self) -> Any:
        manager = self._resolve.GetProjectManager()
        project = manager.GetCurrentProject() if manager is not None else None
        if project is None:
            raise NoProjectError("DaVinci Resolve chưa mở project.")
        return project

    def build(
        self,
        plan: EditPlan,
        target_timeline_id: str,
        progress: Optional[ProgressCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ) -> BuildResult:
        project = self._project()
        media_pool = project.GetMediaPool()
        original_timeline = project.GetCurrentTimeline()
        target = find_timeline(project, target_timeline_id)
        target_id = stable_id(target, str(target.GetName() or ""))
        target_name = str(target.GetName() or "Timeline")
        if target_id != plan.context.target_timeline_id:
            raise ResolveIntegrationError(
                "Timeline đích không khớp kế hoạch; hãy phân tích lại."
            )
        if timeline_fingerprint(target) != plan.context.target_timeline_fingerprint:
            raise ResolveIntegrationError(
                "Timeline đích đã thay đổi sau khi phân tích; hãy phân tích lại."
            )
        if timeline_items(target):
            raise ResolveIntegrationError(
                "Timeline '%s' không còn trống; không thực hiện ghi." % target_name
            )
        if media_pool is None:
            raise ResolveIntegrationError("Project không có Media Pool khả dụng.")
        logger.info(
            "existing_timeline_apply_started run_id=%s timeline_id=%s name=%r",
            plan.context.run_id,
            target_id,
            target_name,
        )
        appended = 0
        created_items: list[Any] = []
        known_counts: dict[tuple[str, int], int] = {}
        validation_warnings: tuple[str, ...] = ()
        try:
            if not project.SetCurrentTimeline(target):
                raise ResolveIntegrationError("Không đặt được Timeline đích làm current.")
            ordered = plan.ordered_chunks
            cursor = float(target.GetStartFrame() or 0)
            for output_number, chunk in enumerate(ordered, 1):
                if cancel_check is not None and cancel_check():
                    raise BuildCancelledError("Đã hủy ghi theo yêu cầu.")
                descriptor = self._descriptor(chunk, cursor)
                logger.info(
                    "append_descriptor run_id=%s output=%d chunk_id=%s parent_id=%s "
                    "name=%r source_fps=%s start=%d end_inclusive=%d "
                    "record_frame=%.6f duration_frames=%d",
                    plan.context.run_id,
                    output_number,
                    chunk.chunk_id,
                    chunk.parent_id,
                    chunk.source_name,
                    chunk.source_fps.source_text or str(float(chunk.source_fps.fraction)),
                    descriptor["startFrame"],
                    descriptor["endFrame"],
                    cursor,
                    chunk.duration_frames,
                )
                result = media_pool.AppendToTimeline([descriptor])
                # Outputs are only ever appended after the last one, so the new items are
                # the tail of each track. Reading just the tail keeps the cost per output
                # constant; _validate re-reads and checks the complete Timeline at the end.
                added_video, added_other = self._take_added(target, known_counts)
                created_items.extend(added_video + added_other)
                if not result:
                    raise ResolveIntegrationError(
                        "AppendToTimeline không trả về item tại output %d." % output_number
                    )
                if len(added_video) != 1:
                    raise BuildValidationError(
                        "Không định vị được duy nhất video TimelineItem tại output %d; actual %d."
                        % (output_number, len(added_video))
                    )
                inserted = self._record(added_video[0])
                if abs(inserted.start - cursor) > _SUBFRAME_EPSILON:
                    raise BuildValidationError(
                        "Resolve đặt output %d sai vị trí: expected %.6f, actual %.6f."
                        % (output_number, cursor, inserted.start)
                    )
                cursor = inserted.end
                appended += 1
                if progress:
                    progress("Đang ghi đoạn", appended, len(ordered))
            if progress:
                progress("Đang kiểm tra lại", appended, len(ordered))
            validation_warnings = self._validate(
                target,
                ordered,
                plan.context.timeline_fps.fraction,
                plan.context.run_id,
            )
            logger.info(
                "existing_timeline_validated run_id=%s timeline_id=%s name=%r",
                plan.context.run_id,
                target_id,
                target_name,
            )
            return BuildResult(
                success=True,
                timeline_name=target_name,
                timeline_id=target_id,
                appended_count=appended,
                message="Đã ghi và kiểm tra Timeline thành công. Hãy tự lưu Project.",
                warnings=validation_warnings,
            )
        except Exception as exc:
            logger.log(
                logging.INFO if isinstance(exc, BuildCancelledError) else logging.ERROR,
                "existing_timeline_apply_failed run_id=%s timeline_id=%s",
                plan.context.run_id,
                target_id,
                exc_info=not isinstance(exc, BuildCancelledError),
            )
            with suppress(Exception):
                added_video, added_other = self._take_added(target, known_counts)
                created_items.extend(added_video + added_other)
            rollback_error = self._rollback(
                target, created_items, {chunk.parent_id for chunk in plan.ordered_chunks}
            )
            if original_timeline is not None:
                with suppress(Exception):
                    project.SetCurrentTimeline(original_timeline)
            if rollback_error:
                raise ResolveIntegrationError(
                    "Ghi Timeline thất bại và rollback không sạch: %s. "
                    "Không lưu Project; kiểm tra Timeline '%s' thủ công. Lỗi gốc: %s"
                    % (rollback_error, target_name, exc)
                ) from exc
            if isinstance(exc, ResolveIntegrationError):
                raise
            raise ResolveIntegrationError("Ghi Timeline thất bại: %s" % exc) from exc

    @staticmethod
    def _descriptor(chunk: ClipChunk, record_frame: float | None = None) -> dict[str, Any]:
        descriptor: dict[str, Any] = {
            "mediaPoolItem": chunk.media_pool_item_ref,
            "startFrame": chunk.api_start_frame,
            "endFrame": chunk.api_end_frame_inclusive,
        }
        if record_frame is not None:
            descriptor["recordFrame"] = record_frame
        return descriptor

    @staticmethod
    def _item_key(item: Any) -> str:
        return stable_id(item, "object:%d" % id(item))

    @staticmethod
    def _take_added(
        timeline: Any, known_counts: dict[tuple[str, int], int]
    ) -> tuple[list[Any], list[Any]]:
        video: list[Any] = []
        other: list[Any] = []
        for track_type in ("video", "audio", "subtitle"):
            for index in range(1, int(timeline.GetTrackCount(track_type) or 0) + 1):
                items = as_list(timeline.GetItemListInTrack(track_type, index))
                key = (track_type, index)
                added = items[known_counts.get(key, 0) :]
                known_counts[key] = len(items)
                (video if track_type == "video" else other).extend(added)
        return video, other

    @staticmethod
    def _rollback(
        timeline: Any, created_items: Sequence[Any], planned_media: set[str]
    ) -> str:
        unique: dict[str, Any] = {}
        for item in created_items:
            unique[ResolveTimelineBuilder._item_key(item)] = item
        if unique:
            try:
                if not timeline.DeleteClips(list(unique.values()), False):
                    return "Timeline.DeleteClips trả về False"
            except Exception as exc:
                return "Timeline.DeleteClips lỗi: %s" % exc
        remaining = timeline_items(timeline)
        leftovers = [
            item for item in remaining if _media_id(item.GetMediaPoolItem()) in planned_media
        ]
        if leftovers:
            with suppress(Exception):
                timeline.DeleteClips(leftovers, False)
            remaining = timeline_items(timeline)
        if remaining:
            return "Timeline còn %d item sau rollback" % len(remaining)
        logger.info("timeline_rollback_complete deleted_items=%d", len(unique))
        return ""

    def _validate(
        self,
        timeline: Any,
        expected: Sequence[ClipChunk],
        timeline_fps: Fraction,
        run_id: str = "unknown",
    ) -> tuple[str, ...]:
        video_items = self._records(timeline, "video")
        if len(video_items) != len(expected):
            raise BuildValidationError(
                "Sai số lượng video item: expected %d, actual %d"
                % (len(expected), len(video_items))
            )
        expected_parent_sequence = [chunk.parent_id for chunk in expected]
        actual_parent_sequence = [record.media_id for record in video_items]
        if actual_parent_sequence != expected_parent_sequence:
            raise BuildValidationError("Thứ tự MediaPoolItem trên timeline không khớp plan.")
        readback_mismatches = 0
        duration_endpoint_adjustments = 0
        validation_errors: list[str] = []
        for index, (record, chunk) in enumerate(
            zip(video_items, expected, strict=True)
        ):
            output_number = index + 1
            if record.duration <= 0 or record.end <= record.start:
                validation_errors.append(
                    "Duration timeline không hợp lệ tại output %d." % output_number
                )
            if index and abs(record.start - video_items[index - 1].end) > _SUBFRAME_EPSILON:
                validation_errors.append(
                    "Phát hiện gap hoặc overlap tại output %d." % output_number
                )
            raw_start_candidates = {chunk.api_start_frame}
            raw_end_candidates = {chunk.api_end_frame_inclusive}
            scaled_start_candidates = _scaled_frame_candidates(
                chunk.api_start_frame,
                chunk.source_fps.fraction,
                timeline_fps,
            )
            scaled_end_candidates = _scaled_frame_candidates(
                chunk.api_end_frame_inclusive,
                chunk.source_fps.fraction,
                timeline_fps,
            )
            scaled_end_candidates.update(
                value - 1
                for value in _scaled_frame_candidates(
                    chunk.source_range.end_exclusive,
                    chunk.source_fps.fraction,
                    timeline_fps,
                )
                if value > 0
            )
            source_boundary_tolerance = _source_boundary_tolerance(
                chunk.source_fps.fraction,
                timeline_fps,
            )
            raw_readback = _readback_matches(
                record.source_start,
                raw_start_candidates,
                source_boundary_tolerance,
            ) and _readback_matches(
                record.source_end_inclusive,
                raw_end_candidates,
                source_boundary_tolerance,
            )
            scaled_readback = _readback_matches(
                record.source_start, scaled_start_candidates
            ) and _readback_matches(
                record.source_end_inclusive, scaled_end_candidates
            )
            start_candidates = raw_start_candidates | scaled_start_candidates
            end_candidates = raw_end_candidates | scaled_end_candidates
            source_readback_valid = raw_readback or scaled_readback
            source_readback_changed = (
                record.source_start != chunk.api_start_frame
                or record.source_end_inclusive != chunk.api_end_frame_inclusive
            )
            if not source_readback_valid:
                validation_errors.append(
                    "Source range tại output %d không khớp descriptor hoặc phép conform FPS."
                    % output_number
                )
            elif source_readback_changed:
                readback_mismatches += 1
                logger.warning(
                    "source_readback_conformed run_id=%s output=%d chunk_id=%s "
                    "modes=%s expected_start=%d actual_start=%d start_candidates=%s "
                    "expected_end=%d actual_end=%d end_candidates=%s "
                    "source_boundary_tolerance=%d",
                    run_id,
                    output_number,
                    chunk.chunk_id,
                    ",".join(
                        mode
                        for mode, matched in (
                            ("source", raw_readback),
                            ("timeline", scaled_readback),
                        )
                        if matched
                    ),
                    chunk.api_start_frame,
                    record.source_start,
                    sorted(start_candidates),
                    chunk.api_end_frame_inclusive,
                    record.source_end_inclusive,
                    sorted(end_candidates),
                    source_boundary_tolerance,
                )
            actual_duration = record.duration
            expected_duration_exact = chunk.duration_seconds * timeline_fps
            expected_duration = float(expected_duration_exact)
            duration_models: list[tuple[str, Fraction]] = [
                ("planned", expected_duration_exact)
            ]
            actual_source_span = record.source_end_inclusive - record.source_start + 1
            if actual_source_span > 0 and raw_readback:
                duration_models.append(
                    (
                        "source_readback",
                        Fraction(actual_source_span, 1)
                        * timeline_fps
                        / chunk.source_fps.fraction,
                    )
                )
                endpoint_source_span = (
                    record.source_end_inclusive - record.source_start
                )
                if endpoint_source_span > 0:
                    duration_models.append(
                        (
                            "source_endpoint_readback",
                            Fraction(endpoint_source_span, 1)
                            * timeline_fps
                            / chunk.source_fps.fraction,
                        )
                    )
            if actual_source_span > 0 and scaled_readback:
                duration_models.append(
                    ("timeline_readback", Fraction(actual_source_span, 1))
                )
            unique_duration_models: list[tuple[str, Fraction]] = []
            seen_duration_estimates: set[Fraction] = set()
            for label, estimate in duration_models:
                if estimate not in seen_duration_estimates:
                    unique_duration_models.append((label, estimate))
                    seen_duration_estimates.add(estimate)
            duration_ranges = [
                (
                    label,
                    estimate,
                    *_duration_bounds(
                        estimate,
                        allow_endpoint_loss=(label != "source_endpoint_readback"),
                    ),
                )
                for label, estimate in unique_duration_models
            ]
            accepted_duration_text = ",".join(
                "%s:[%d,%d]" % (label, minimum, maximum)
                for label, _estimate, minimum, maximum, _floor, _ceil in duration_ranges
            )
            logger.info(
                "validation_item run_id=%s output=%d chunk_id=%s parent_id=%s "
                "planned_source=[%d,%d] actual_source=[%d,%d] "
                "planned_timeline_duration=%.6f actual_timeline_duration=%.6f "
                "accepted_timeline_duration=%s actual_timeline_range=[%.6f,%.6f] "
                "subframe_precision=%s",
                run_id,
                output_number,
                chunk.chunk_id,
                chunk.parent_id,
                chunk.api_start_frame,
                chunk.api_end_frame_inclusive,
                record.source_start,
                record.source_end_inclusive,
                expected_duration,
                actual_duration,
                accepted_duration_text,
                record.start,
                record.end,
                record.subframe_precision,
            )
            interval_duration = record.end - record.start
            if abs(actual_duration - interval_duration) > _SUBFRAME_EPSILON:
                validation_errors.append(
                    "Duration API không khớp timeline range tại output %d: "
                    "duration %.3f, end-start %.3f."
                    % (output_number, actual_duration, interval_duration)
                )
            duration_is_accepted = any(
                minimum - _SUBFRAME_EPSILON
                <= actual_duration
                <= maximum + _SUBFRAME_EPSILON
                for _label, _estimate, minimum, maximum, _floor, _ceil in duration_ranges
            )
            duration_is_normally_quantized = any(
                floor_value - _SUBFRAME_EPSILON
                <= actual_duration
                <= ceil_value + _SUBFRAME_EPSILON
                for label, _estimate, _minimum, _maximum, floor_value, ceil_value
                in duration_ranges
                if label != "source_endpoint_readback"
            )
            if not duration_is_accepted:
                validation_errors.append(
                    "Sai duration tại output %d: expected khoảng %.3f frame timeline, "
                    "các miền conform %s, actual %.3f."
                    % (
                        output_number,
                        expected_duration,
                        accepted_duration_text,
                        actual_duration,
                    )
                )
            elif not duration_is_normally_quantized:
                duration_endpoint_adjustments += 1
                logger.warning(
                    "duration_endpoint_conformed run_id=%s output=%d chunk_id=%s "
                    "expected=%.6f accepted_ranges=%s actual=%.6f",
                    run_id,
                    output_number,
                    chunk.chunk_id,
                    expected_duration,
                    accepted_duration_text,
                    actual_duration,
                )
        for previous, current in zip(expected, expected[1:], strict=False):
            if previous.parent_id == current.parent_id:
                validation_errors.append("Hai chunk cùng parent đứng cạnh nhau.")
        if validation_errors:
            for issue in validation_errors:
                logger.error("timeline_validation_issue run_id=%s issue=%r", run_id, issue)
            raise BuildValidationError(
                "Post-build validation có %d lỗi; lỗi đầu tiên: %s"
                % (len(validation_errors), validation_errors[0])
            )
        self._validate_audio(timeline, expected, video_items)
        logger.info(
            "timeline_validation_complete run_id=%s items=%d source_readback_conformed=%d "
            "duration_endpoint_conformed=%d",
            run_id,
            len(expected),
            readback_mismatches,
            duration_endpoint_adjustments,
        )
        warnings: list[str] = []
        if readback_mismatches:
            warnings.append(
                "Resolve đã conform source-frame read-back cho %d/%d đoạn; "
                "media, thứ tự, duration, gap và audio vẫn hợp lệ."
                % (readback_mismatches, len(expected))
            )
        if duration_endpoint_adjustments:
            warnings.append(
                "Resolve đã lượng tử hóa duration theo endpoint cho %d/%d đoạn; "
                "source range và timeline interval vẫn hợp lệ."
                % (duration_endpoint_adjustments, len(expected))
            )
        return tuple(warnings)

    @staticmethod
    def _records(timeline: Any, track_type: str) -> list[_TimelineItemRecord]:
        records: list[_TimelineItemRecord] = []
        track_count = int(timeline.GetTrackCount(track_type) or 0)
        for track_index in range(1, track_count + 1):
            items = as_list(timeline.GetItemListInTrack(track_type, track_index))
            records.extend(ResolveTimelineBuilder._record(item) for item in items)
        return sorted(records, key=lambda record: (record.start, record.end))

    @staticmethod
    def _record(item: Any) -> _TimelineItemRecord:
        media_item = item.GetMediaPoolItem()
        start, start_is_precise = ResolveTimelineBuilder._frame_value(item, "GetStart")
        end, end_is_precise = ResolveTimelineBuilder._frame_value(item, "GetEnd")
        if callable(getattr(item, "GetDuration", None)):
            duration, duration_is_precise = ResolveTimelineBuilder._frame_value(
                item, "GetDuration"
            )
        else:
            duration = end - start
            duration_is_precise = start_is_precise and end_is_precise
        return _TimelineItemRecord(
            start=start,
            end=end,
            duration=duration,
            subframe_precision=(
                start_is_precise and end_is_precise and duration_is_precise
            ),
            source_start=int(item.GetSourceStartFrame()),
            source_end_inclusive=int(item.GetSourceEndFrame()),
            media_id=_media_id(media_item) if media_item is not None else "",
        )

    @staticmethod
    def _frame_value(item: Any, method_name: str) -> tuple[float, bool]:
        """Read a TimelineItem frame value with Resolve 21 subframe precision.

        Older Resolve wrappers and test doubles may expose only the historical
        no-argument form. Falling back on TypeError keeps those environments
        compatible while the validation log records whether all values were
        obtained at subframe precision.
        """
        method = getattr(item, method_name, None)
        if not callable(method):
            raise BuildValidationError(
                "TimelineItem không hỗ trợ phương thức %s." % method_name
            )
        try:
            return float(method(True)), True
        except TypeError:
            return float(method()), False

    def _validate_audio(
        self,
        timeline: Any,
        expected: Sequence[ClipChunk],
        video_items: Sequence[_TimelineItemRecord],
    ) -> None:
        audio_records = self._records(timeline, "audio")
        audio_by_media: dict[str, list[_TimelineItemRecord]] = {}
        for audio in audio_records:
            audio_by_media.setdefault(audio.media_id, []).append(audio)
        for chunk, video in zip(expected, video_items, strict=True):
            if not chunk.has_audio:
                continue
            matches = [
                audio
                for audio in audio_by_media.get(chunk.parent_id, [])
                if abs(audio.start - video.start) <= _SUBFRAME_EPSILON
                and abs(audio.end - video.end) <= _SUBFRAME_EPSILON
                and abs(audio.duration - video.duration) <= _SUBFRAME_EPSILON
            ]
            if not matches:
                raise BuildValidationError(
                    "Không tìm thấy audio đồng bộ cho chunk %s." % chunk.chunk_id
                )

