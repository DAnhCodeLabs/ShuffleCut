from __future__ import annotations

import unittest
from dataclasses import replace

from shufflecut.domain.chunking import plan_chunks
from shufflecut.domain.models import PlanConfig
from tests.helpers import source


class ChunkingTests(unittest.TestCase):
    def test_metadata_failure_has_specific_rejection_reason(self) -> None:
        broken = replace(
            source("broken", 10),
            has_video=False,
            warnings=("METADATA_ERROR: missing duration",),
        )
        result = plan_chunks([broken], PlanConfig())
        self.assertEqual(result.rejected[0].reason_code, "METADATA_ERROR")
        self.assertEqual(result.rejected[0].message, "missing duration")

    def setUp(self) -> None:
        self.config = PlanConfig()

    def test_trim_happens_before_five_second_filter(self) -> None:
        result = plan_chunks([source("six", 6)], self.config)
        self.assertEqual(result.chunks, ())
        self.assertEqual(result.rejected[0].reason_code, "POST_TRIM_TOO_SHORT")

    def test_exact_five_seconds_after_trim_is_kept(self) -> None:
        result = plan_chunks([source("seven", 7)], self.config)
        self.assertEqual(len(result.chunks), 1)
        self.assertEqual(result.chunks[0].duration_frames, 5 * 30)

    def test_exact_twenty_seconds_after_trim_is_split_in_two(self) -> None:
        result = plan_chunks(
            [source("twenty-two", 22), source("separator", 12)], self.config
        )
        durations = [
            chunk.duration_frames
            for chunk in result.chunks
            if chunk.parent_id == "twenty-two"
        ]
        self.assertEqual(durations, [300, 300])

    def test_thirty_seconds_after_trim_becomes_two_fifteen_second_chunks(self) -> None:
        result = plan_chunks(
            [source("thirty-two", 32), source("separator", 12)], self.config
        )
        durations = [
            chunk.duration_frames
            for chunk in result.chunks
            if chunk.parent_id == "thirty-two"
        ]
        self.assertEqual(durations, [450, 450])

    def test_remainder_is_preserved_without_gap(self) -> None:
        result = plan_chunks(
            [source("sixty-one", 63)]
            + [source("separator-%d" % index, 12) for index in range(3)],
            self.config,
        )
        chunks = tuple(
            chunk for chunk in result.chunks if chunk.parent_id == "sixty-one"
        )
        self.assertEqual(sum(chunk.duration_frames for chunk in chunks), 61 * 30)
        self.assertLessEqual(
            max(chunk.duration_frames for chunk in chunks)
            - min(chunk.duration_frames for chunk in chunks),
            1,
        )
        for previous, current in zip(chunks, chunks[1:], strict=False):
            self.assertEqual(previous.source_range.end_exclusive, current.source_range.start)

    def test_rebalances_other_parent_for_feasibility(self) -> None:
        result = plan_chunks([source("dominant", 102), source("separator", 42)], self.config)
        counts: dict[str, int] = {}
        for chunk in result.chunks:
            counts[chunk.parent_id] = counts.get(chunk.parent_id, 0) + 1
        self.assertEqual(counts, {"dominant": 5, "separator": 4})
        self.assertTrue(any(w.code == "CHUNK_COUNT_REBALANCED" for w in result.warnings))

    def test_business_example_ten_sources_becomes_twelve_outputs(self) -> None:
        sources = [source("short", 4)]
        sources.extend(source("normal-%d" % index, 12) for index in range(6))
        sources.extend(source("long-%d" % index, 30) for index in range(3))
        result = plan_chunks(sources, self.config)
        self.assertEqual(len(result.rejected), 1)
        self.assertEqual(len(result.chunks), 12)
        self.assertEqual(sum(chunk.kind.value == "unsplit" for chunk in result.chunks), 6)
        self.assertEqual(sum(chunk.kind.value == "split" for chunk in result.chunks), 6)


if __name__ == "__main__":
    unittest.main()

