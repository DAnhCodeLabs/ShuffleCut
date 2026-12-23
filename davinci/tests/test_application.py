from __future__ import annotations

import unittest
from dataclasses import replace
from typing import Optional

from shufflecut.application.contracts import (
    AnalysisRequest,
    ApplyCancelled,
    BuildResult,
    CancelCheck,
    ConnectionInfo,
    ProgressCallback,
    RunState,
    SourceCollection,
    TimelineOption,
    UiState,
)
from shufflecut.application.controller import AppController
from shufflecut.application.service import AutomationService
from shufflecut.domain.models import EditPlan, FrameRange
from shufflecut.integration.resolve_backend import ResolveBackend
from tests.helpers import FakeResolve, context, source


class FakeBackend:
    def __init__(self) -> None:
        self.sources = [source("a", 12), source("b", 12)]
        self.build_calls = 0
        self.collected_seeds: list[int] = []

    def connect(self) -> ConnectionInfo:
        return ConnectionInfo(
            connected=True,
            resolve_version="21.0.3.7",
            product_name="DaVinci Resolve",
            project_id="project-1",
            project_name="Test Project",
            source_folder_id="folder-1",
            source_folder_name="Master",
            timelines=(TimelineOption("timeline-original", "Original", "30", True, 0),),
        )

    def collect_sources(
        self,
        request: AnalysisRequest,
        run_id: str,
        progress: Optional[ProgressCallback] = None,
    ) -> SourceCollection:
        if progress:
            progress("Đọc nguồn", len(self.sources), len(self.sources))
        if request.random_seed is None:
            raise AssertionError("Service must resolve an automatic shuffle seed")
        self.collected_seeds.append(request.random_seed)
        project_context = replace(
            context(request.random_seed),
            run_id=run_id,
            target_timeline_id=request.target_timeline_id,
            target_timeline_name="Original",
        )
        return SourceCollection(project_context, tuple(self.sources))

    def build_timeline(
        self,
        plan: EditPlan,
        target_timeline_id: str,
        progress: Optional[ProgressCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ) -> BuildResult:
        self.build_calls += 1
        if progress:
            progress("Tạo timeline", len(plan.ordered_chunks), len(plan.ordered_chunks))
        return BuildResult(
            True,
            "Original",
            target_timeline_id,
            len(plan.ordered_chunks),
            "OK",
        )


class FakeView:
    def __init__(self) -> None:
        self.states: list[UiState] = []
        self.errors: list[tuple[str, str]] = []

    def render(self, state: UiState) -> None:
        self.states.append(state)

    def show_error(self, title: str, message: str) -> None:
        self.errors.append((title, message))


class ApplicationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = FakeBackend()
        self.saved_plans: list[EditPlan] = []
        self.service = AutomationService(
            self.backend,
            plan_sink=self.saved_plans.append,
            seed_factory=lambda: 8675309,
        )
        self.view = FakeView()
        self.controller = AppController(self.service, self.view)
        self.request = AnalysisRequest("timeline-original", "folder-1")

    def test_analyze_apply_happy_path_and_manifest_sink(self) -> None:
        self.controller.bootstrap()
        self.controller.analyze(self.request)
        self.assertEqual(self.controller.state.run_state, RunState.PLAN_READY)
        self.assertEqual(len(self.saved_plans), 1)
        self.assertEqual(self.saved_plans[0].context.random_seed, 8675309)
        self.controller.apply()
        self.assertEqual(self.controller.state.run_state, RunState.SUCCESS)
        self.assertEqual(self.backend.build_calls, 1)
        self.assertEqual(self.backend.collected_seeds, [8675309, 8675309])

    def test_each_analysis_gets_a_new_automatic_seed(self) -> None:
        generated = iter((101, 202))
        service = AutomationService(self.backend, seed_factory=lambda: next(generated))
        controller = AppController(service, self.view)
        controller.bootstrap()

        controller.analyze(self.request)
        first_plan = controller.state.plan
        controller.analyze(self.request)
        second_plan = controller.state.plan

        assert first_plan is not None
        assert second_plan is not None
        self.assertEqual(first_plan.context.random_seed, 101)
        self.assertEqual(second_plan.context.random_seed, 202)

    def test_changed_source_blocks_apply_as_stale(self) -> None:
        self.controller.bootstrap()
        self.controller.analyze(self.request)
        changed = self.backend.sources[0]
        self.backend.sources[0] = replace(
            changed,
            source_range=FrameRange(
                changed.source_range.start,
                changed.source_range.end_exclusive + 1,
            ),
        )
        self.controller.apply()
        self.assertEqual(self.controller.state.run_state, RunState.PLAN_STALE)
        self.assertEqual(self.backend.build_calls, 0)
        self.assertTrue(self.view.errors)

    def test_cancel_keeps_the_plan_ready_and_reports_rollback(self) -> None:
        def stop(
            plan: EditPlan,
            target_timeline_id: str,
            progress: Optional[ProgressCallback] = None,
            cancel_check: Optional[CancelCheck] = None,
        ) -> BuildResult:
            assert cancel_check is not None
            self.assertFalse(cancel_check())
            self.controller.cancel_apply()
            self.assertTrue(cancel_check())
            raise ApplyCancelled("stopped")

        self.backend.build_timeline = stop  # type: ignore[method-assign]
        self.controller.bootstrap()
        self.controller.cancel_apply()
        self.controller.analyze(self.request)
        self.controller.apply()
        self.assertEqual(self.controller.state.run_state, RunState.PLAN_READY)
        self.assertIn("hoàn tác", self.controller.state.status_detail)
        self.assertEqual(self.view.errors, [])

    def test_choosing_another_timeline_discards_the_plan(self) -> None:
        self.controller.bootstrap()
        self.controller.analyze(self.request)
        self.controller.timeline_changed()
        self.assertEqual(self.controller.state.run_state, RunState.READY)
        self.assertIsNone(self.controller.state.plan)
        self.controller.apply()
        self.assertEqual(self.backend.build_calls, 0)

    def test_analysis_uses_the_bin_selected_at_that_moment(self) -> None:
        self.controller.bootstrap()
        seen: list[str] = []
        collect = self.backend.collect_sources

        def recording(
            request: AnalysisRequest,
            run_id: str,
            progress: Optional[ProgressCallback] = None,
        ) -> SourceCollection:
            seen.append(request.source_folder_id)
            return collect(request, run_id, progress)

        self.backend.collect_sources = recording  # type: ignore[method-assign]
        connection = replace(self.backend.connect(), source_folder_id="folder-2")
        self.backend.connect = lambda: connection  # type: ignore[method-assign]
        self.controller.analyze(self.request)
        self.assertEqual(seen, ["folder-2"])

    def test_apply_is_ignored_without_ready_plan(self) -> None:
        self.controller.bootstrap()
        self.controller.apply()
        self.assertEqual(self.backend.build_calls, 0)

    def test_resolve_connection_lists_existing_timeline_and_media_folder(self) -> None:
        connection = ResolveBackend(FakeResolve()).connect()
        self.assertTrue(connection.connected)
        self.assertEqual(connection.project_id, "project-1")
        self.assertEqual(connection.source_folder_id, "folder-1")
        self.assertEqual(len(connection.timelines), 1)
        self.assertTrue(connection.timelines[0].is_empty)


if __name__ == "__main__":
    unittest.main()
