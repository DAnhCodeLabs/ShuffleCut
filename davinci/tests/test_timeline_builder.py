from __future__ import annotations

import unittest
from dataclasses import replace
from fractions import Fraction
from typing import Any
from unittest.mock import patch

from shufflecut.application.contracts import ApplyCancelled
from shufflecut.domain.models import FrameRange
from shufflecut.domain.planning import create_edit_plan
from shufflecut.integration.errors import BuildValidationError, ResolveIntegrationError
from shufflecut.integration.resolve_context import timeline_fingerprint
from shufflecut.integration.timeline_builder import ResolveTimelineBuilder
from tests.helpers import (
    FakeMediaItem,
    FakeResolve,
    FakeTimeline,
    FakeTimelineItem,
    context,
    rate,
    source,
)


class TimelineBuilderTests(unittest.TestCase):
    def test_nonempty_selected_timeline_is_never_modified(self) -> None:
        resolve = FakeResolve()
        existing_media = FakeMediaItem("existing", "existing")
        existing = FakeTimelineItem(existing_media, 0, 29, 0, 30)
        resolve.project.original.video_items.append(existing)
        base = create_edit_plan(context(), [source("a", 12)])
        plan = replace(
            base,
            context=replace(
                base.context,
                target_timeline_fingerprint=timeline_fingerprint(resolve.project.original),
            ),
        )

        with self.assertRaises(ResolveIntegrationError):
            ResolveTimelineBuilder(resolve).build(plan, "timeline-original")

        self.assertEqual(resolve.project.original.video_items, [existing])

    def test_partial_append_failure_removes_created_video_and_audio(self) -> None:
        resolve = FakeResolve()
        original_append = resolve.project.media_pool.AppendToTimeline
        calls = 0

        def fail_second(
            descriptors: list[dict[str, Any]],
        ) -> list[FakeTimelineItem] | None:
            nonlocal calls
            calls += 1
            if calls == 2:
                return None
            return original_append(descriptors)

        resolve.project.media_pool.AppendToTimeline = fail_second  # type: ignore[method-assign]
        plan = create_edit_plan(context(), [source("a", 12), source("b", 12)])

        with self.assertRaises(ResolveIntegrationError):
            ResolveTimelineBuilder(resolve).build(plan, "timeline-original")

        self.assertEqual(resolve.project.original.video_items, [])
        self.assertEqual(resolve.project.original.audio_items, [])

    def test_existing_timeline_build_validates_without_saving(self) -> None:
        resolve = FakeResolve()
        plan = create_edit_plan(context(), [source("a", 12), source("b", 12)])
        result = ResolveTimelineBuilder(resolve).build(
            plan, "timeline-original"
        )
        self.assertTrue(result.success)
        self.assertEqual(result.appended_count, 2)
        self.assertEqual(resolve.project.original.GetName(), "Original")
        self.assertIs(resolve.project.current_timeline, resolve.project.original)
        self.assertFalse(resolve.manager.saved)
        video = resolve.project.original.video_items
        self.assertEqual(video[1].GetStart(True), video[0].GetEnd(True))

    def test_cancel_removes_everything_written_so_far(self) -> None:
        resolve = FakeResolve()
        plan = create_edit_plan(context(), [source("s%d" % i, 12) for i in range(5)])
        written: list[int] = []

        with self.assertRaises(ApplyCancelled):
            ResolveTimelineBuilder(resolve).build(
                plan,
                "timeline-original",
                progress=lambda _phase, current, _total: written.append(current),
                cancel_check=lambda: len(written) >= 3,
            )

        self.assertEqual(written, [1, 2, 3])
        self.assertEqual(resolve.project.original.video_items, [])
        self.assertEqual(resolve.project.original.audio_items, [])

    def test_exception_inside_append_still_rolls_back_its_items(self) -> None:
        resolve = FakeResolve()
        original_append = resolve.project.media_pool.AppendToTimeline

        def append_then_raise(descriptors: list[dict[str, Any]]) -> None:
            original_append(descriptors)
            raise RuntimeError("host error")

        resolve.project.media_pool.AppendToTimeline = append_then_raise  # type: ignore[method-assign]
        plan = create_edit_plan(context(), [source("a", 12), source("b", 12)])
        with self.assertRaisesRegex(ResolveIntegrationError, "host error"):
            ResolveTimelineBuilder(resolve).build(plan, "timeline-original")
        self.assertEqual(resolve.project.original.video_items, [])
        self.assertEqual(resolve.project.original.audio_items, [])

    def test_item_reads_grow_linearly_with_outputs(self) -> None:
        def reads(count: int) -> int:
            total = 0
            original = FakeTimelineItem.GetStart

            def counted(self: FakeTimelineItem, precise: bool = False) -> int | float:
                nonlocal total
                total += 1
                return original(self, precise)

            resolve = FakeResolve()
            plan = create_edit_plan(
                context(), [source("s%d" % index, 12) for index in range(count)]
            )
            with patch.object(FakeTimelineItem, "GetStart", counted):
                ResolveTimelineBuilder(resolve).build(plan, "timeline-original")
            return total

        self.assertLessEqual(reads(80), 2 * reads(40) + 10)

    def test_append_failure_rolls_back_selected_timeline(self) -> None:
        resolve = FakeResolve(fail_append=True)
        plan = create_edit_plan(context(), [source("a", 12), source("b", 12)])
        with self.assertRaises(ResolveIntegrationError):
            ResolveTimelineBuilder(resolve).build(
                plan, "timeline-original"
            )
        self.assertIs(resolve.project.current_timeline, resolve.project.original)
        self.assertEqual(resolve.project.original.video_items, [])
        self.assertEqual(resolve.project.original.audio_items, [])
        self.assertEqual(len(resolve.project.timelines), 1)
        self.assertFalse(resolve.manager.saved)

    def test_mixed_fps_conformed_source_readback_is_logged_as_warning(self) -> None:
        plan = create_edit_plan(context(), [source("a", 12, fps=60)])
        timeline = FakeTimeline("Conformed", "timeline-conformed")
        media_item = FakeMediaItem("a", "a")
        video = FakeTimelineItem(media_item, 30, 329, 0, 300)
        timeline.video_items.append(video)
        timeline.audio_items.append(FakeTimelineItem(media_item, 30, 329, 0, 300))

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            plan.ordered_chunks,
            Fraction(30, 1),
            "mixed-fps-test",
        )

        self.assertEqual(len(warnings), 1)
        self.assertIn("conform", warnings[0])

    def test_rate_aware_validation_rejects_wrong_timeline_duration(self) -> None:
        plan = create_edit_plan(context(), [source("a", 12, fps=60)])
        timeline = FakeTimeline("Bad Duration", "timeline-bad-duration")
        media_item = FakeMediaItem("a", "a")
        timeline.video_items.append(FakeTimelineItem(media_item, 30, 329, 0, 290))
        timeline.audio_items.append(FakeTimelineItem(media_item, 30, 329, 0, 290))

        with self.assertRaises(BuildValidationError):
            ResolveTimelineBuilder(FakeResolve())._validate(
                timeline,
                plan.ordered_chunks,
                Fraction(30, 1),
                "bad-duration-test",
            )

    def test_endpoint_model_does_not_accept_two_missing_same_rate_frames(self) -> None:
        plan = create_edit_plan(
            context(),
            [source("a", 12, has_audio=False)],
        )
        timeline = FakeTimeline("Too Short", "timeline-too-short")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(FakeTimelineItem(media_item, 30, 329, 0, 298))

        with self.assertRaises(BuildValidationError):
            ResolveTimelineBuilder(FakeResolve())._validate(
                timeline,
                plan.ordered_chunks,
                Fraction(30, 1),
                "same-rate-too-short-test",
            )

    def test_subframe_duration_accepts_23976_source_on_2997_timeline(self) -> None:
        base_plan = create_edit_plan(context(), [source("a", 12, has_audio=False)])
        chunk = replace(
            base_plan.ordered_chunks[0],
            source_range=FrameRange(24, 295),
            source_fps=replace(rate(24), numerator=24000, denominator=1001, source_text="23.976"),
        )
        timeline = FakeTimeline("Subframe", "timeline-subframe")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(
            FakeTimelineItem(
                media_item,
                23,
                293,
                0,
                337,
                subframe_start=0.0,
                subframe_end=337.0,
                subframe_duration=337.0,
            )
        )

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            (chunk,),
            Fraction(30000, 1001),
            "subframe-duration-test",
        )

        self.assertEqual(len(warnings), 2)
        self.assertTrue(any("source-frame" in warning for warning in warnings))
        self.assertTrue(any("duration" in warning for warning in warnings))

    def test_exact_23976_to_2997_endpoint_distance_from_live_log_is_valid(self) -> None:
        base_plan = create_edit_plan(context(), [source("a", 14, has_audio=False)])
        chunk = replace(
            base_plan.ordered_chunks[0],
            source_range=FrameRange(24, 316),
            source_fps=replace(
                rate(24),
                numerator=24000,
                denominator=1001,
                source_text="23.976",
            ),
        )
        timeline = FakeTimeline("Live Endpoint", "timeline-live-endpoint")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(FakeTimelineItem(media_item, 23, 314, 0, 363))

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            (chunk,),
            Fraction(30000, 1001),
            "live-endpoint-test",
        )

        self.assertEqual(len(warnings), 2)
        self.assertIn("source-frame", warnings[0])
        self.assertIn("duration", warnings[1])

    def test_60_to_2997_source_boundary_quantization_from_live_log_is_valid(self) -> None:
        base_plan = create_edit_plan(
            context(),
            [source("a", 13, fps=60, has_audio=False)],
        )
        chunk = replace(
            base_plan.ordered_chunks[0],
            source_range=FrameRange(676, 1291),
        )
        timeline = FakeTimeline("Live 60 FPS", "timeline-live-60fps")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(FakeTimelineItem(media_item, 676, 1288, 0, 306))

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            (chunk,),
            Fraction(30000, 1001),
            "live-60fps-test",
        )

        self.assertEqual(len(warnings), 1)
        self.assertIn("source-frame", warnings[0])

    def test_2997_to_24_source_boundary_ceiling_from_live_log_is_valid(self) -> None:
        base_plan = create_edit_plan(
            context(),
            [source("a", 17, has_audio=False)],
        )
        chunk = replace(
            base_plan.ordered_chunks[0],
            source_range=FrameRange(469, 907),
            source_fps=replace(
                rate(30),
                numerator=30000,
                denominator=1001,
                source_text="29.97",
            ),
        )
        timeline = FakeTimeline("Live 29.97 to 24", "timeline-live-2997-to-24")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(FakeTimelineItem(media_item, 469, 904, 0, 349))

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            (chunk,),
            Fraction(24, 1),
            "live-2997-to-24-test",
        )

        self.assertEqual(len(warnings), 1)
        self.assertIn("source-frame", warnings[0])

    def test_5994_to_24_source_boundary_ceiling_from_live_log_is_valid(self) -> None:
        base_plan = create_edit_plan(
            context(),
            [source("a", 15, fps=60, has_audio=False)],
        )
        chunk = replace(
            base_plan.ordered_chunks[0],
            source_range=FrameRange(60, 830),
            source_fps=replace(
                rate(60),
                numerator=60000,
                denominator=1001,
                source_text="59.94",
            ),
        )
        timeline = FakeTimeline("Live 59.94 to 24", "timeline-live-5994-to-24")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(FakeTimelineItem(media_item, 60, 826, 0, 307))

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            (chunk,),
            Fraction(24, 1),
            "live-5994-to-24-test",
        )

        self.assertEqual(len(warnings), 1)
        self.assertIn("source-frame", warnings[0])

    def test_source_boundary_beyond_one_timeline_frame_is_rejected(self) -> None:
        base_plan = create_edit_plan(
            context(),
            [source("a", 17, has_audio=False)],
        )
        chunk = replace(
            base_plan.ordered_chunks[0],
            source_range=FrameRange(469, 907),
            source_fps=replace(
                rate(30),
                numerator=30000,
                denominator=1001,
                source_text="29.97",
            ),
        )
        timeline = FakeTimeline("Outside Boundary", "timeline-outside-boundary")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(FakeTimelineItem(media_item, 469, 903, 0, 349))

        with self.assertRaisesRegex(BuildValidationError, "Source range"):
            ResolveTimelineBuilder(FakeResolve())._validate(
                timeline,
                (chunk,),
                Fraction(24, 1),
                "outside-boundary-test",
            )

    def test_duration_endpoint_quantization_accepts_25_source_on_2997_timeline(self) -> None:
        plan = create_edit_plan(context(), [source("a", 12, fps=25)])
        timeline = FakeTimeline("Endpoint Quantized", "timeline-endpoint-quantized")
        media_item = FakeMediaItem("a", "a")
        timeline.video_items.append(FakeTimelineItem(media_item, 25, 274, 0, 298))
        timeline.audio_items.append(FakeTimelineItem(media_item, 25, 274, 0, 298))

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            plan.ordered_chunks,
            Fraction(30000, 1001),
            "endpoint-quantized-test",
        )

        self.assertEqual(len(warnings), 1)
        self.assertIn("duration", warnings[0])

    def test_duration_uses_validated_source_readback_span(self) -> None:
        base_plan = create_edit_plan(context(), [source("a", 11, fps=25, has_audio=False)])
        chunk = replace(
            base_plan.ordered_chunks[0],
            source_range=FrameRange(25, 252),
        )
        timeline = FakeTimeline("Source Span", "timeline-source-span")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(FakeTimelineItem(media_item, 25, 250, 0, 270))

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            (chunk,),
            Fraction(30000, 1001),
            "source-span-test",
        )

        self.assertEqual(len(warnings), 1)
        self.assertIn("source-frame", warnings[0])

    def test_duration_api_must_match_timeline_range(self) -> None:
        plan = create_edit_plan(context(), [source("a", 12, has_audio=False)])
        timeline = FakeTimeline("Inconsistent Duration", "timeline-inconsistent-duration")
        media_item = FakeMediaItem("a", "a", has_audio=False)
        timeline.video_items.append(
            FakeTimelineItem(media_item, 30, 329, 0, 300, subframe_duration=299.0)
        )

        with self.assertRaisesRegex(BuildValidationError, "Duration API"):
            ResolveTimelineBuilder(FakeResolve())._validate(
                timeline,
                plan.ordered_chunks,
                Fraction(30, 1),
                "inconsistent-duration-test",
            )

    def test_legacy_timeline_item_frame_api_still_validates(self) -> None:
        plan = create_edit_plan(context(), [source("a", 12)])
        timeline = FakeTimeline("Legacy", "timeline-legacy")
        media_item = FakeMediaItem("a", "a")
        timeline.video_items.append(
            FakeTimelineItem(media_item, 30, 329, 0, 300, supports_subframe=False)
        )
        timeline.audio_items.append(
            FakeTimelineItem(media_item, 30, 329, 0, 300, supports_subframe=False)
        )

        warnings = ResolveTimelineBuilder(FakeResolve())._validate(
            timeline,
            plan.ordered_chunks,
            Fraction(30, 1),
            "legacy-api-test",
        )

        self.assertEqual(warnings, ())

    def test_rate_aware_validation_rejects_unexplained_source_offset(self) -> None:
        plan = create_edit_plan(context(), [source("a", 12, fps=60)])
        timeline = FakeTimeline("Bad Source", "timeline-bad-source")
        media_item = FakeMediaItem("a", "a")
        timeline.video_items.append(FakeTimelineItem(media_item, 100, 399, 0, 300))
        timeline.audio_items.append(FakeTimelineItem(media_item, 100, 399, 0, 300))

        with self.assertRaises(BuildValidationError):
            ResolveTimelineBuilder(FakeResolve())._validate(
                timeline,
                plan.ordered_chunks,
                Fraction(30, 1),
                "bad-source-test",
            )


if __name__ == "__main__":
    unittest.main()

