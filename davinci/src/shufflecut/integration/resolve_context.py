"""Read-only helpers for project, Media Pool folder and target Timeline context."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from typing import Any

from shufflecut.application.contracts import TimelineOption

from .errors import InvalidSourceError, NoProjectError


def stable_id(value: Any, fallback: str = "") -> str:
    for method_name in ("GetUniqueId", "GetMediaId"):
        method = getattr(value, method_name, None)
        if callable(method):
            result = method()
            if result:
                return str(result)
    return fallback


def current_project(resolve: Any) -> Any:
    manager = resolve.GetProjectManager()
    project = manager.GetCurrentProject() if manager is not None else None
    if project is None:
        raise NoProjectError("DaVinci Resolve chưa mở project.")
    return project


def current_folder(project: Any) -> Any:
    media_pool = project.GetMediaPool()
    folder = media_pool.GetCurrentFolder() if media_pool is not None else None
    if folder is None:
        raise InvalidSourceError("Không xác định được Media Pool folder hiện tại.")
    return folder


def as_list(value: object) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, dict):
        return list(value.values())
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes)):
        return list(value)
    return []


def folder_items_recursive(folder: Any) -> list[Any]:
    """Return original Media Pool items from the selected folder tree once."""
    result: list[Any] = []
    seen_folders: set[str] = set()
    seen_items: set[str] = set()

    def visit(candidate: Any) -> None:
        folder_key = stable_id(candidate, "object:%d" % id(candidate))
        if folder_key in seen_folders:
            return
        seen_folders.add(folder_key)
        for item in as_list(candidate.GetClipList()):
            item_key = stable_id(item, "object:%d" % id(item))
            if item_key not in seen_items:
                seen_items.add(item_key)
                result.append(item)
        method = getattr(candidate, "GetSubFolderList", None)
        if callable(method):
            for child in as_list(method()):
                visit(child)

    visit(folder)
    return result


def iter_timelines(project: Any) -> Iterable[Any]:
    for index in range(1, int(project.GetTimelineCount() or 0) + 1):
        timeline = project.GetTimelineByIndex(index)
        if timeline is not None:
            yield timeline


def find_timeline(project: Any, timeline_id: str) -> Any:
    if not timeline_id:
        raise InvalidSourceError("Bạn chưa chọn Timeline đích.")
    for timeline in iter_timelines(project):
        if stable_id(timeline, str(timeline.GetName() or "")) == timeline_id:
            return timeline
    raise InvalidSourceError(
        "Timeline đã chọn không còn tồn tại; hãy bấm Làm mới và chọn lại."
    )


def timeline_items(timeline: Any) -> list[Any]:
    items: list[Any] = []
    for track_type in ("video", "audio", "subtitle"):
        for index in range(1, int(timeline.GetTrackCount(track_type) or 0) + 1):
            items.extend(as_list(timeline.GetItemListInTrack(track_type, index)))
    return items


def timeline_fingerprint(timeline: Any) -> str:
    payload: list[tuple[str, int, str, str, str]] = []
    for track_type in ("video", "audio", "subtitle"):
        for index in range(1, int(timeline.GetTrackCount(track_type) or 0) + 1):
            for item in as_list(timeline.GetItemListInTrack(track_type, index)):
                start = _safe_method(item, "GetStart")
                end = _safe_method(item, "GetEnd")
                payload.append(
                    (
                        track_type,
                        index,
                        stable_id(item, str(_safe_method(item, "GetName"))),
                        str(start),
                        str(end),
                    )
                )
    encoded = json.dumps(
        {
            "timeline_id": stable_id(timeline, str(timeline.GetName() or "")),
            "name": str(timeline.GetName() or ""),
            "items": payload,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def timeline_option(timeline: Any) -> TimelineOption:
    items = timeline_items(timeline)
    setting = getattr(timeline, "GetSetting", None)
    fps_text = str(setting("timelineFrameRate") or "") if callable(setting) else ""
    return TimelineOption(
        timeline_id=stable_id(timeline, str(timeline.GetName() or "")),
        name=str(timeline.GetName() or "Timeline"),
        fps_text=fps_text,
        is_empty=not items,
        item_count=len(items),
    )


def _safe_method(value: Any, method_name: str) -> object:
    method = getattr(value, method_name, None)
    if not callable(method):
        return ""
    try:
        return method()
    except (TypeError, ValueError, RuntimeError):
        return ""
