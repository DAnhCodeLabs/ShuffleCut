"""Shared domain and Resolve API fakes."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from shufflecut.domain.models import (
    FrameRange,
    ProjectContext,
    RationalFrameRate,
    SourceClipSnapshot,
)


def rate(fps: int = 30) -> RationalFrameRate:
    return RationalFrameRate(fps, 1, fps, False, str(fps))


def source(
    source_id: str,
    seconds: int,
    fps: int = 30,
    parent_id: str | None = None,
    has_audio: bool = True,
) -> SourceClipSnapshot:
    item = FakeMediaItem(parent_id or source_id, source_id)
    return SourceClipSnapshot(
        source_id=source_id,
        parent_id=parent_id or source_id,
        display_name=source_id,
        source_range=FrameRange(0, seconds * fps),
        source_fps=rate(fps),
        has_video=True,
        has_audio=has_audio,
        media_pool_item_ref=item,
    )


def context(seed: int = 1234) -> ProjectContext:
    from shufflecut.integration.resolve_context import timeline_fingerprint

    target = FakeTimeline("Original", "timeline-original")
    return ProjectContext(
        run_id="run-1234",
        resolve_version="21.0.3.7",
        project_id="project-1",
        project_name="Test Project",
        timeline_fps=rate(30),
        timeline_start_timecode="01:00:00:00",
        timeline_start_frame=0,
        audio_sample_rate=48000,
        source_ref="folder-1",
        random_seed=seed,
        target_timeline_id="timeline-original",
        target_timeline_name="Original",
        target_timeline_fingerprint=timeline_fingerprint(target),
    )


class FakeMediaItem:
    def __init__(self, media_id: str, name: str = "Clip", has_audio: bool = True) -> None:
        self.media_id = media_id
        self.name = name
        self.has_audio = has_audio

    def GetMediaId(self) -> str:
        return self.media_id

    def GetUniqueId(self) -> str:
        return self.media_id

    def GetName(self) -> str:
        return self.name


class FakeTimelineItem:
    def __init__(
        self,
        media_item: FakeMediaItem,
        source_start: int,
        source_end: int,
        start: int,
        end: int,
        *,
        subframe_start: float | None = None,
        subframe_end: float | None = None,
        subframe_duration: float | None = None,
        supports_subframe: bool = True,
    ) -> None:
        self.media_item = media_item
        self.source_start = source_start
        self.source_end = source_end
        self.start = start
        self.end = end
        self.subframe_start = float(start) if subframe_start is None else subframe_start
        self.subframe_end = float(end) if subframe_end is None else subframe_end
        self.subframe_duration = (
            self.subframe_end - self.subframe_start
            if subframe_duration is None
            else subframe_duration
        )
        self.supports_subframe = supports_subframe
        self.item_id = "item-%d" % id(self)

    def GetUniqueId(self) -> str:
        return self.item_id

    def GetName(self) -> str:
        return self.media_item.GetName()

    def GetMediaPoolItem(self) -> FakeMediaItem:
        return self.media_item

    def GetSourceStartFrame(self) -> int:
        return self.source_start

    def GetSourceEndFrame(self) -> int:
        return self.source_end

    def GetStart(self, subframe_precision: bool = False) -> int | float:
        if subframe_precision:
            if not self.supports_subframe:
                raise TypeError("subframe_precision is not supported")
            return self.subframe_start
        return self.start

    def GetEnd(self, subframe_precision: bool = False) -> int | float:
        if subframe_precision:
            if not self.supports_subframe:
                raise TypeError("subframe_precision is not supported")
            return self.subframe_end
        return self.end

    def GetDuration(self, subframe_precision: bool = False) -> int | float:
        if subframe_precision:
            if not self.supports_subframe:
                raise TypeError("subframe_precision is not supported")
            return self.subframe_duration
        return self.end - self.start


class FakeTimeline:
    def __init__(self, name: str, timeline_id: str) -> None:
        self.name = name
        self.timeline_id = timeline_id
        self.video_items: list[FakeTimelineItem] = []
        self.audio_items: list[FakeTimelineItem] = []
        self.subtitle_items: list[FakeTimelineItem] = []

    def GetName(self) -> str:
        return self.name

    def SetName(self, name: str) -> bool:
        self.name = name
        return True

    def GetUniqueId(self) -> str:
        return self.timeline_id

    def GetTrackCount(self, track_type: str) -> int:
        return 1 if track_type in {"video", "audio", "subtitle"} else 0

    def GetItemListInTrack(self, track_type: str, track_index: int) -> list[FakeTimelineItem]:
        if track_index != 1:
            return []
        if track_type == "video":
            return self.video_items
        if track_type == "audio":
            return self.audio_items
        return self.subtitle_items

    def GetSetting(self, name: str) -> str:
        return "30" if name == "timelineFrameRate" else ""

    def GetStartFrame(self) -> int:
        return 0

    def GetStartTimecode(self) -> str:
        return "01:00:00:00"

    def DeleteClips(self, items: list[FakeTimelineItem], ripple: bool = False) -> bool:
        del ripple
        for collection in (self.video_items, self.audio_items, self.subtitle_items):
            collection[:] = [item for item in collection if item not in items]
        return True


class FakeFolder:
    def __init__(self, clips: list[FakeMediaItem] | None = None) -> None:
        self.clips = clips or []

    def GetClipList(self) -> list[FakeMediaItem]:
        return self.clips

    def GetSubFolderList(self) -> list["FakeFolder"]:
        return []

    def GetUniqueId(self) -> str:
        return "folder-1"

    def GetName(self) -> str:
        return "Master"


class FakeMediaPool:
    def __init__(self, project: "FakeProject", fail_append: bool = False) -> None:
        self.project = project
        self.fail_append = fail_append
        self.folder = FakeFolder()

    def GetCurrentFolder(self) -> FakeFolder:
        return self.folder

    def CreateEmptyTimeline(self, name: str) -> FakeTimeline:
        timeline = FakeTimeline(name, "timeline-%d" % (len(self.project.timelines) + 1))
        self.project.timelines.append(timeline)
        return timeline

    def AppendToTimeline(self, descriptors: list[dict[str, Any]]) -> list[FakeTimelineItem] | None:
        if self.fail_append:
            return None
        timeline = self.project.current_timeline
        if timeline is None:
            return None
        created = []
        cursor = timeline.video_items[-1].end if timeline.video_items else 0
        for descriptor in descriptors:
            cursor = int(descriptor.get("recordFrame", cursor))
            duration = int(descriptor["endFrame"]) - int(descriptor["startFrame"]) + 1
            media_item = descriptor["mediaPoolItem"]
            video = FakeTimelineItem(
                media_item,
                int(descriptor["startFrame"]),
                int(descriptor["endFrame"]),
                cursor,
                cursor + duration,
            )
            timeline.video_items.append(video)
            created.append(video)
            if media_item.has_audio:
                timeline.audio_items.append(
                    FakeTimelineItem(
                        media_item,
                        int(descriptor["startFrame"]),
                        int(descriptor["endFrame"]),
                        cursor,
                        cursor + duration,
                    )
                )
            cursor += duration
        return created


class FakeProject:
    def __init__(self, fail_append: bool = False) -> None:
        self.name = "Fake Project"
        self.original = FakeTimeline("Original", "timeline-original")
        self.timelines = [self.original]
        self.current_timeline: FakeTimeline | None = self.original
        self.media_pool = FakeMediaPool(self, fail_append)

    def GetName(self) -> str:
        return self.name

    def GetUniqueId(self) -> str:
        return "project-1"

    def GetSetting(self, name: str) -> str:
        if name == "timelineFrameRate":
            return "30"
        if name == "timelineSampleRate":
            return "48000"
        return ""

    def GetMediaPool(self) -> FakeMediaPool:
        return self.media_pool

    def GetCurrentTimeline(self) -> FakeTimeline | None:
        return self.current_timeline

    def SetCurrentTimeline(self, timeline: FakeTimeline) -> bool:
        self.current_timeline = timeline
        return True

    def GetTimelineCount(self) -> int:
        return len(self.timelines)

    def GetTimelineByIndex(self, index: int) -> FakeTimeline:
        return self.timelines[index - 1]


class FakeProjectManager:
    def __init__(self, project: FakeProject) -> None:
        self.project = project
        self.saved = False

    def GetCurrentProject(self) -> FakeProject:
        return self.project

    def SaveProject(self) -> bool:
        self.saved = True
        return True


class FakeResolve:
    def __init__(self, fail_append: bool = False) -> None:
        self.project = FakeProject(fail_append)
        self.manager = FakeProjectManager(self.project)

    def GetProjectManager(self) -> FakeProjectManager:
        return self.manager

    def GetVersionString(self) -> str:
        return "21.0.3.7"

    def GetProductName(self) -> str:
        return "DaVinci Resolve"


def replace_source_range(
    clip: SourceClipSnapshot, start: int, end_exclusive: int
) -> SourceClipSnapshot:
    return replace(clip, source_range=FrameRange(start, end_exclusive))

