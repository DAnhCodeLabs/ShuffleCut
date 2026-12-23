from __future__ import annotations

import unittest

from shufflecut.domain.models import PlanConfig
from shufflecut.domain.planning import create_edit_plan
from tests.helpers import context, source


class PlanningTests(unittest.TestCase):
    def test_output_limit_fails_before_scheduling(self) -> None:
        clips = [source("long-%d" % index, 42) for index in range(3)]
        with self.assertRaisesRegex(ValueError, "vượt giới hạn an toàn"):
            create_edit_plan(context(), clips, PlanConfig(maximum_output_items=5))

    def test_plan_digest_and_order_are_reproducible(self) -> None:
        sources = [source("a", 32), source("b", 32), source("c", 12)]
        first = create_edit_plan(context(44), sources)
        second = create_edit_plan(context(44), sources)
        self.assertTrue(first.ready_to_apply)
        self.assertEqual(first.plan_digest, second.plan_digest)
        self.assertEqual(
            [chunk.chunk_id for chunk in first.ordered_chunks],
            [chunk.chunk_id for chunk in second.ordered_chunks],
        )


if __name__ == "__main__":
    unittest.main()

