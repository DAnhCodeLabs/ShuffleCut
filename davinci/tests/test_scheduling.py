from __future__ import annotations

import unittest

from shufflecut.domain.chunking import plan_chunks
from shufflecut.domain.models import PlanConfig
from shufflecut.domain.scheduling import SchedulingError, constrained_shuffle
from tests.helpers import source


class SchedulingTests(unittest.TestCase):
    def test_complete_pool_is_shuffled_without_adjacent_parent(self) -> None:
        sources = [source("short-%d" % index, 12) for index in range(6)]
        sources.extend(source("long-%d" % index, 32) for index in range(3))
        sources.append(source("removed", 6))
        result = plan_chunks(sources, PlanConfig())
        ordered = constrained_shuffle(result.chunks, seed=2026)
        self.assertEqual(len(ordered), 12)
        self.assertEqual(len(result.rejected), 1)
        self.assertEqual({chunk.kind.value for chunk in ordered}, {"unsplit", "split"})
        for previous, current in zip(ordered, ordered[1:], strict=False):
            self.assertNotEqual(previous.parent_id, current.parent_id)

    def test_same_seed_is_reproducible(self) -> None:
        chunks = plan_chunks(
            [source("a", 32), source("b", 32), source("c", 12)], PlanConfig()
        ).chunks
        first = constrained_shuffle(chunks, 42)
        second = constrained_shuffle(chunks, 42)
        self.assertEqual([item.chunk_id for item in first], [item.chunk_id for item in second])

    def test_split_sources_are_spread_over_the_whole_output(self) -> None:
        sources = [source("single-%d" % index, 12) for index in range(100)]
        sources.extend(source("long-%d" % index, 60) for index in range(40))
        chunks = plan_chunks(sources, PlanConfig()).chunks
        overall = sum(chunk.kind.value == "split" for chunk in chunks) / len(chunks)
        shares = []
        for seed in range(20):
            quarter = constrained_shuffle(chunks, seed)[: len(chunks) // 4]
            shares.append(sum(c.kind.value == "split" for c in quarter) / len(quarter))
        self.assertAlmostEqual(sum(shares) / len(shares), overall, delta=0.06)

    def test_every_feasible_mix_is_scheduled_completely(self) -> None:
        import random
        from types import SimpleNamespace

        rng = random.Random(7)
        for seed in range(400):
            counts = [rng.randint(1, 9) for _ in range(rng.randint(1, 7))]
            pool = [
                SimpleNamespace(parent_id="p%d" % parent, chunk_id="%d-%d" % (parent, index))
                for parent, count in enumerate(counts)
                for index in range(count)
            ]
            feasible = 2 * max(counts) <= sum(counts) + 1
            if not feasible:
                with self.assertRaises(SchedulingError):
                    constrained_shuffle(pool, seed)  # type: ignore[arg-type]
                continue
            ordered = constrained_shuffle(pool, seed)  # type: ignore[arg-type]
            self.assertEqual(
                sorted(item.chunk_id for item in ordered), sorted(i.chunk_id for i in pool)
            )
            for previous, current in zip(ordered, ordered[1:], strict=False):
                self.assertNotEqual(previous.parent_id, current.parent_id)

    def test_impossible_sequence_is_rejected(self) -> None:
        planned = plan_chunks(
            [source("a", 102)]
            + [source("separator-%d" % index, 12) for index in range(4)],
            PlanConfig(),
        ).chunks
        dominant = tuple(chunk for chunk in planned if chunk.parent_id == "a")
        separator = tuple(
            chunk for chunk in planned if chunk.parent_id == "separator-0"
        )
        with self.assertRaises(SchedulingError):
            constrained_shuffle(dominant + separator, 1)


if __name__ == "__main__":
    unittest.main()

