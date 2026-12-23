from __future__ import annotations

import unittest
from typing import Any

from shufflecut.application.contracts import AnalysisRequest
from shufflecut.integration.source_collector import (
    ResolveSourceCollector,
    _clean_int,
    _unsupported_media_reason,
)


class FakeItem:
    def __init__(
        self,
        item_id: str,
        properties: dict[str, Any],
        direct_properties: dict[str, Any] | None = None,
    ) -> None:
        self.item_id = item_id
        self.properties = properties
        self.direct_properties = direct_properties or properties

    def GetClipProperty(self, name: str | None = None) -> object:
        if name is None:
            return self.properties
        return self.direct_properties.get(name, "")

    def GetMediaId(self) -> str:
        return self.item_id

    def GetUniqueId(self) -> str:
        return self.item_id

    def GetName(self) -> str:
        return self.item_id + ".mp4"


class FakeFolder:
    def __init__(
        self,
        items: list[FakeItem],
        children: list["FakeFolder"] | None = None,
        folder_id: str = "folder-1",
        name: str = "Master",
    ) -> None:
        self.items = items
        self.children = children or []
        self.folder_id = folder_id
        self.name = name

    def GetClipList(self) -> list[FakeItem]:
        return self.items

    def GetUniqueId(self) -> str:
        return self.folder_id

    def GetName(self) -> str:
        return self.name

    def GetSubFolderList(self) -> list["FakeFolder"]:
        return self.children


class FakeMediaPool:
    def __init__(self, items: list[FakeItem]) -> None:
        self.folder = FakeFolder(items)

    def GetCurrentFolder(self) -> FakeFolder:
        return self.folder


class FakeTimeline:
    def GetSetting(self, name: str) -> str:
        return "30" if name == "timelineFrameRate" else ""

    def GetStartTimecode(self) -> str:
        return "01:00:00:00"

    def GetStartFrame(self) -> int:
        return 0

    def GetUniqueId(self) -> str:
        return "timeline-1"

    def GetName(self) -> str:
        return "Timeline 1"

    def GetTrackCount(self, track_type: str) -> int:
        del track_type
        return 1

    def GetItemListInTrack(self, track_type: str, index: int) -> list[object]:
        del track_type, index
        return []


class FakeProject:
    def __init__(self, items: list[FakeItem]) -> None:
        self.media_pool = FakeMediaPool(items)
        self.timeline = FakeTimeline()

    def GetCurrentTimeline(self) -> FakeTimeline:
        return self.timeline

    def GetMediaPool(self) -> FakeMediaPool:
        return self.media_pool

    def GetSetting(self, name: str) -> str:
        if name == "timelineFrameRate":
            return "30"
        if name == "timelineSampleRate":
            return "48000"
        return ""

    def GetUniqueId(self) -> str:
        return "project-1"

    def GetName(self) -> str:
        return "Test Project"

    def GetTimelineCount(self) -> int:
        return 1

    def GetTimelineByIndex(self, index: int) -> FakeTimeline:
        if index != 1:
            raise IndexError(index)
        return self.timeline


class FakeManager:
    def __init__(self, project: FakeProject) -> None:
        self.project = project

    def GetCurrentProject(self) -> FakeProject:
        return self.project


class FakeResolve:
    def __init__(self, items: list[FakeItem]) -> None:
        self.manager = FakeManager(FakeProject(items))

    def GetProjectManager(self) -> FakeManager:
        return self.manager

    def GetVersionString(self) -> str:
        return "21.0.3.7"


def collect(items: list[FakeItem]) -> tuple[Any, ...]:
    request = AnalysisRequest("timeline-1", "folder-1", 1234)
    result = ResolveSourceCollector(FakeResolve(items)).collect(request, "run-1")
    return result.sources


class SourceCollectorTests(unittest.TestCase):
    def test_collects_original_items_recursively_once(self) -> None:
        root_item = FakeItem(
            "root-video",
            {"FPS": "30", "Frames": "300", "Resolution": "1920x1080"},
        )
        child_item = FakeItem(
            "child-video",
            {"FPS": "25", "Frames": "250", "Resolution": "1920x1080"},
        )
        resolve = FakeResolve([root_item])
        resolve.manager.project.media_pool.folder.children.append(
            FakeFolder([child_item], folder_id="folder-2", name="Child")
        )
        request = AnalysisRequest("timeline-1", "folder-1", 1234)

        result = ResolveSourceCollector(resolve).collect(request, "run-recursive")

        self.assertEqual([item.parent_id for item in result.sources], ["root-video", "child-video"])

    def test_still_image_is_preserved_as_typed_rejection_input(self) -> None:
        item = FakeItem(
            "still-1",
            {
                "Type": "Still",
                "File Path": "D:/media/frame.png",
                "Resolution": "1920x1080",
            },
        )
        source = collect([item])[0]
        self.assertFalse(source.has_video)
        self.assertTrue(source.warnings[0].startswith("STILL_IMAGE:"))

    def test_integers_with_decimals_or_separators_keep_their_magnitude(self) -> None:
        for text, expected in {
            "48000.0": 48000,
            "48,000": 48000,
            "1.234.567": 1234567,
            "5.1": 5,
            "2 (Stereo)": 2,
            "-3": -3,
        }.items():
            self.assertEqual(_clean_int(text), expected, text)
        self.assertEqual(_clean_int("n/a", 7), 7)

    def test_image_sequence_is_footage_but_single_frame_is_a_still(self) -> None:
        sequence = FakeItem("seq", {"File Path": r"C:\media\shot_[0001-0240].exr"})
        single = FakeItem("one", {"File Path": r"C:\media\shot_0001.exr"})
        self.assertIsNone(_unsupported_media_reason(sequence, sequence.properties))
        self.assertIsNotNone(_unsupported_media_reason(single, single.properties))

    def test_video_does_not_require_video_codec_property(self) -> None:
        item = FakeItem(
            "video-1",
            {"FPS": "29.97", "Frames": "300", "Resolution": "1920x1080"},
        )
        source = collect([item])[0]
        self.assertTrue(source.has_video)
        self.assertEqual(source.source_range.end_exclusive, 300)

    def test_rational_fps_from_direct_property_lookup(self) -> None:
        item = FakeItem(
            "video-1",
            {"Resolution": "1920x1080"},
            {"FPS": "30000/1001", "Frames": "600", "Resolution": "1920x1080"},
        )
        source = collect([item])[0]
        self.assertEqual(
            (source.source_fps.numerator, source.source_fps.denominator),
            (30000, 1001),
        )
        self.assertEqual(source.source_range.end_exclusive, 600)

    def test_missing_video_fps_falls_back_to_timeline_rate_with_warning(self) -> None:
        item = FakeItem(
            "video-1",
            {"Type": "Video", "Frames": "300", "Resolution": "1920x1080"},
        )
        source = collect([item])[0]
        self.assertTrue(source.has_video)
        self.assertEqual(source.source_fps.nominal_fps, 30)
        self.assertTrue(source.warnings[0].startswith("FPS_FALLBACK_TO_TIMELINE:"))

    def test_bad_item_is_isolated_and_valid_item_is_preserved(self) -> None:
        bad = FakeItem("bad", {})
        good = FakeItem(
            "good",
            {"FPS": "25", "Frames": "250", "Video Codec": "H.264"},
        )
        sources = collect([bad, good])
        self.assertEqual(len(sources), 2)
        self.assertFalse(sources[0].has_video)
        self.assertTrue(sources[0].warnings[0].startswith("METADATA_ERROR:"))
        self.assertTrue(sources[1].has_video)

    def test_audio_only_item_is_not_mislabeled_as_metadata_error(self) -> None:
        item = FakeItem(
            "audio-1",
            {"Type": "Audio", "Duration": "00:00:10:00", "Audio Codec": "AAC"},
        )
        source = collect([item])[0]
        self.assertFalse(source.has_video)
        self.assertTrue(source.has_audio)
        self.assertEqual(source.warnings, ())


if __name__ == "__main__":
    unittest.main()
