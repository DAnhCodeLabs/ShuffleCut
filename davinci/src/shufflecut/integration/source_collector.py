"""Read Resolve objects into immutable source snapshots."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any, Iterable, Optional

from shufflecut.application.contracts import (
    AnalysisRequest,
    ProgressCallback,
    SourceCollection,
)
from shufflecut.domain.frame_math import parse_frame_rate, timecode_to_frames
from shufflecut.domain.models import (
    FrameRange,
    ProjectContext,
    RationalFrameRate,
    SourceClipSnapshot,
)

from .errors import InvalidSourceError
from .resolve_context import (
    current_folder,
    current_project,
    find_timeline,
    folder_items_recursive,
    stable_id,
    timeline_fingerprint,
    timeline_items,
)

logger = logging.getLogger(__name__)


def _clean_int(value: object, default: Optional[int] = None) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    match = re.search(r"-?\d+(?:[.,]\d+)*", str(value or ""))
    if match is not None:
        text = match.group(0)
        if re.fullmatch(r"-?\d{1,3}(?:[.,]\d{3})+", text):
            return int(re.sub(r"[.,]", "", text))
        return int(re.split(r"[.,]", text, maxsplit=1)[0])
    if default is not None:
        return default
    raise ValueError("Expected an integer value, got %r" % value)


def _truthy(value: object) -> bool:
    return str(value or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
        "offline",
    }


def _item_property(item: Any, properties: Mapping[str, Any], *names: str) -> Any:
    """Read a property snapshot first, then use Resolve's keyed lookup fallback."""
    lowered = {str(key).lower(): value for key, value in properties.items()}
    property_present = False
    for name in names:
        if name.lower() in lowered:
            property_present = True
            value = lowered[name.lower()]
            if value not in (None, ""):
                return value
    if property_present:
        return ""
    getter = getattr(item, "GetClipProperty", None)
    if not callable(getter):
        return ""
    for name in names:
        try:
            value = getter(name)
        except Exception:
            continue
        if not isinstance(value, Mapping) and value not in (None, ""):
            return value
    return ""


def _duration_frames(
    item: Any, properties: Mapping[str, Any], rate: RationalFrameRate
) -> int:
    raw_frames = _item_property(item, properties, "Frames", "Frame Count")
    try:
        frames = _clean_int(raw_frames)
        if frames > 0:
            return frames
    except ValueError:
        pass
    duration = str(_item_property(item, properties, "Duration")).strip()
    if duration:
        duration_rate = rate
        if ";" in duration and not rate.drop_frame:
            duration_rate = RationalFrameRate(
                rate.numerator,
                rate.denominator,
                rate.nominal_fps,
                True,
                rate.source_text + " DF",
            )
        frames = timecode_to_frames(duration, duration_rate)
        if frames > 0:
            return frames
    raise InvalidSourceError("Không xác định được số frame của media item.")


def _item_id(item: Any) -> str:
    for method_name in ("GetMediaId", "GetUniqueId"):
        method = getattr(item, method_name, None)
        if callable(method):
            try:
                value = method()
            except Exception:
                continue
            if value:
                return str(value)
    raise InvalidSourceError("MediaPoolItem không cung cấp unique ID.")


def _project_rate(project: Any, timeline: Any) -> RationalFrameRate:
    value = ""
    if timeline is not None:
        value = timeline.GetSetting("timelineFrameRate") or ""
    if not value:
        value = project.GetSetting("timelineFrameRate") or ""
    return parse_frame_rate(value)


def _media_flags(
    item: Any, properties: Mapping[str, Any]
) -> tuple[bool, bool, Optional[int]]:
    clip_type = str(_item_property(item, properties, "Type", "Clip Type")).strip().lower()
    video_codec = str(_item_property(item, properties, "Video Codec")).strip()
    resolution = str(_item_property(item, properties, "Resolution")).strip()
    raw_fps = str(_item_property(item, properties, "FPS", "Frame Rate")).strip()
    audio_codec = str(_item_property(item, properties, "Audio Codec")).strip()
    audio_channels_raw = _item_property(
        item, properties, "Audio Ch", "Audio Channels"
    )
    audio_channels = _clean_int(audio_channels_raw, 0) or None
    explicitly_audio_only = "audio" in clip_type and "video" not in clip_type
    has_video = not explicitly_audio_only and bool(
        video_codec or resolution or raw_fps or "video" in clip_type
    )
    has_audio = bool(audio_codec or audio_channels or "audio" in clip_type)
    return has_video, has_audio, audio_channels


def _unsupported_media_reason(
    item: Any, properties: Mapping[str, Any]
) -> tuple[str, str] | None:
    name = _safe_item_name(item)
    clip_type = str(_item_property(item, properties, "Type", "Clip Type")).lower()
    file_path = str(_item_property(item, properties, "File Path")).lower()
    if name.startswith("__TOOLDAVINCI_") or any(
        marker in clip_type for marker in ("timeline", "compound", "multicam", "generator")
    ):
        return (
            "UNSUPPORTED_GENERATED_ITEM",
            "Item dựng nội bộ không phải video nguồn gốc.",
        )
    still_extensions = (
        ".bmp",
        ".dpx",
        ".exr",
        ".gif",
        ".heic",
        ".jpeg",
        ".jpg",
        ".png",
        ".tif",
        ".tiff",
        ".webp",
    )
    # Resolve names an image sequence "shot_[0001-0240].exr"; that is real footage.
    is_sequence = re.search(r"\[\d+-\d+\]", file_path) is not None
    if "still" in clip_type or (file_path.endswith(still_extensions) and not is_sequence):
        return ("STILL_IMAGE", "Ảnh tĩnh không thuộc tập video nguồn.")
    return None


def _source_rate(
    item: Any,
    properties: Mapping[str, Any],
    fallback: RationalFrameRate,
    has_video: bool,
) -> tuple[RationalFrameRate, tuple[str, ...]]:
    raw_fps = _item_property(item, properties, "FPS", "Frame Rate")
    try:
        return parse_frame_rate(raw_fps), ()
    except ValueError:
        if not has_video:
            return fallback, ()
        warning = (
            "FPS_FALLBACK_TO_TIMELINE: metadata FPS %r không hợp lệ; dùng FPS timeline %s."
            % (raw_fps, fallback.source_text or str(float(fallback.fraction)))
        )
        return fallback, (warning,)


def _safe_item_name(item: Any) -> str:
    try:
        return str(item.GetName() or "Unknown")
    except Exception:
        return "Unknown"


def _safe_fallback_id(item: Any, index: int) -> str:
    for method_name in ("GetUniqueId", "GetMediaId"):
        method = getattr(item, method_name, None)
        if callable(method):
            try:
                value = method()
            except Exception:
                continue
            if value:
                return str(value)
    return "unreadable-media-%d" % index


class ResolveSourceCollector:
    def __init__(self, resolve: Any) -> None:
        self._resolve = resolve

    def _project(self) -> Any:
        return current_project(self._resolve)

    def collect(
        self,
        request: AnalysisRequest,
        run_id: str,
        progress: Optional[ProgressCallback] = None,
    ) -> SourceCollection:
        project = self._project()
        timeline = find_timeline(project, request.target_timeline_id)
        existing_items = timeline_items(timeline)
        if existing_items:
            raise InvalidSourceError(
                "Timeline '%s' không trống (%d item). Hãy chọn một Timeline trống."
                % (timeline.GetName(), len(existing_items))
            )
        rate = _project_rate(project, timeline)
        media_pool = project.GetMediaPool()
        if media_pool is None:
            raise InvalidSourceError("Project không có Media Pool khả dụng.")

        folder = current_folder(project)
        source_ref = stable_id(folder, str(folder.GetName() or ""))
        if request.source_folder_id and request.source_folder_id != source_ref:
            raise InvalidSourceError(
                "Media Pool folder đã thay đổi; hãy bấm Làm mới trước khi phân tích."
            )
        items = folder_items_recursive(folder)
        sources = self._collect_media_pool(items, rate, progress)

        if request.random_seed is None:
            raise InvalidSourceError("Thiếu seed xáo trộn nội bộ.")
        project_id = str(project.GetUniqueId() or project.GetName())
        start_timecode = (
            str(timeline.GetStartTimecode()) if timeline is not None else "01:00:00:00"
        )
        start_frame = int(timeline.GetStartFrame() or 0) if timeline is not None else 0
        sample_rate = _clean_int(project.GetSetting("timelineSampleRate"), 48000)
        context = ProjectContext(
            run_id=run_id,
            resolve_version=str(self._resolve.GetVersionString() or "unknown"),
            project_id=project_id,
            project_name=str(project.GetName() or "Untitled Project"),
            timeline_fps=rate,
            timeline_start_timecode=start_timecode,
            timeline_start_frame=start_frame,
            audio_sample_rate=sample_rate,
            source_ref=source_ref,
            random_seed=request.random_seed,
            target_timeline_id=stable_id(timeline, str(timeline.GetName() or "")),
            target_timeline_name=str(timeline.GetName() or "Timeline"),
            target_timeline_fingerprint=timeline_fingerprint(timeline),
        )
        logger.info(
            "source_collection_complete run_id=%s source_ref=%s count=%d "
            "timeline_fps=%s timeline_start_frame=%d",
            run_id,
            source_ref,
            len(sources),
            rate.source_text or str(float(rate.fraction)),
            start_frame,
        )
        for source in sources:
            logger.info(
                "source_snapshot run_id=%s source_id=%s parent_id=%s name=%r "
                "range=[%d,%d) fps=%s video=%s audio=%s offline=%s warnings=%r",
                run_id,
                source.source_id,
                source.parent_id,
                source.display_name,
                source.source_range.start,
                source.source_range.end_exclusive,
                source.source_fps.source_text or str(float(source.source_fps.fraction)),
                source.has_video,
                source.has_audio,
                source.is_offline,
                source.warnings,
            )
        return SourceCollection(context, tuple(sources))

    def _collect_media_pool(
        self,
        items: Iterable[Any],
        fallback_rate: RationalFrameRate,
        progress: Optional[ProgressCallback],
    ) -> list[SourceClipSnapshot]:
        materialized = list(items)
        sources: list[SourceClipSnapshot] = []
        for index, item in enumerate(materialized, 1):
            if progress:
                progress("Đang đọc clip", index, len(materialized))
            try:
                properties = item.GetClipProperty() or {}
                if not isinstance(properties, Mapping):
                    properties = {}
                unsupported = _unsupported_media_reason(item, properties)
                if unsupported is not None:
                    fallback_id = _safe_fallback_id(item, index)
                    sources.append(
                        SourceClipSnapshot(
                            source_id=fallback_id,
                            parent_id=fallback_id,
                            display_name=_safe_item_name(item),
                            source_range=FrameRange(0, 1),
                            source_fps=fallback_rate,
                            has_video=False,
                            has_audio=False,
                            media_pool_item_ref=item,
                            file_path=str(
                                _item_property(item, properties, "File Path")
                            )
                            or None,
                            warnings=("%s: %s" % unsupported,),
                        )
                    )
                    continue
                has_video, has_audio, audio_channels = _media_flags(item, properties)
                fps, warnings = _source_rate(
                    item, properties, fallback_rate, has_video
                )
                frames = _duration_frames(item, properties, fps)
                parent_id = _item_id(item)
                sources.append(
                    SourceClipSnapshot(
                        source_id=parent_id,
                        parent_id=parent_id,
                        display_name=str(item.GetName() or "Unnamed Clip"),
                        source_range=FrameRange(0, frames),
                        source_fps=fps,
                        has_video=has_video,
                        has_audio=has_audio,
                        media_pool_item_ref=item,
                        file_path=str(
                            _item_property(item, properties, "File Path")
                        ) or None,
                        start_timecode=str(
                            _item_property(item, properties, "Start TC")
                        ) or None,
                        audio_channels=audio_channels,
                        is_offline=_truthy(
                            _item_property(
                                item, properties, "Media Offline", "Offline"
                            )
                        ),
                        warnings=warnings,
                    )
                )
            except Exception as exc:
                logger.warning(
                    "source_metadata_unreadable index=%d name=%r error=%s",
                    index,
                    _safe_item_name(item),
                    exc,
                )
                fallback_id = _safe_fallback_id(item, index)
                sources.append(
                    SourceClipSnapshot(
                        source_id=fallback_id,
                        parent_id=fallback_id,
                        display_name=_safe_item_name(item),
                        source_range=FrameRange(0, 1),
                        source_fps=parse_frame_rate("24"),
                        has_video=False,
                        has_audio=False,
                        media_pool_item_ref=item,
                        warnings=("METADATA_ERROR: %s" % exc,),
                    )
                )
        return sources

