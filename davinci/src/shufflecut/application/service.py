"""Use-case service that keeps domain planning separate from Resolve integration."""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from typing import Callable, Optional

from shufflecut.domain.models import ClipChunk, EditPlan, PlanConfig
from shufflecut.domain.planning import create_edit_plan, create_source_fingerprint

from .contracts import (
    AnalysisRequest,
    AutomationBackend,
    BuildResult,
    CancelCheck,
    ConnectionInfo,
    ProgressCallback,
)

logger = logging.getLogger(__name__)


class StalePlanError(RuntimeError):
    pass


class AutomationService:
    def __init__(
        self,
        backend: AutomationBackend,
        config: Optional[PlanConfig] = None,
        plan_sink: Optional[Callable[[EditPlan], object]] = None,
        seed_factory: Optional[Callable[[], int]] = None,
    ) -> None:
        self._backend = backend
        self._config = config or PlanConfig()
        self._plan_sink = plan_sink
        self._seed_factory = seed_factory or self._automatic_seed

    @staticmethod
    def _automatic_seed() -> int:
        return uuid.uuid4().int & 0x7FFFFFFFFFFFFFFF

    def connect(self) -> ConnectionInfo:
        return self._backend.connect()

    def analyze(
        self,
        request: AnalysisRequest,
        progress: Optional[ProgressCallback] = None,
    ) -> EditPlan:
        run_id = str(uuid.uuid4())
        seed = (
            request.random_seed
            if request.random_seed is not None
            else self._seed_factory()
        )
        effective_request = replace(request, random_seed=seed)
        logger.info(
            "analysis_started run_id=%s target_timeline_id=%s source_folder_id=%s seed=%d",
            run_id,
            request.target_timeline_id,
            request.source_folder_id,
            seed,
        )
        collection = self._backend.collect_sources(effective_request, run_id, progress)
        plan = create_edit_plan(collection.context, collection.sources, self._config)
        if self._plan_sink is not None:
            self._plan_sink(plan)
        logger.info(
            "plan_ready run_id=%s digest=%s sources=%d rejected=%d output=%d",
            run_id,
            plan.plan_digest,
            plan.summary.source_count,
            plan.summary.rejected_count,
            plan.summary.output_count,
        )
        return plan

    def apply(
        self,
        request: AnalysisRequest,
        plan: EditPlan,
        progress: Optional[ProgressCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ) -> BuildResult:
        verification_request = replace(
            request,
            random_seed=plan.context.random_seed,
        )
        verification = self._backend.collect_sources(
            verification_request,
            plan.context.run_id,
            progress,
        )
        current_fingerprint = create_source_fingerprint(
            verification.context, verification.sources
        )
        if current_fingerprint != plan.source_fingerprint:
            logger.warning(
                "plan_stale run_id=%s expected_fingerprint=%s actual_fingerprint=%s",
                plan.context.run_id,
                plan.source_fingerprint,
                current_fingerprint,
            )
            raise StalePlanError(
                "Project hoặc nguồn đã thay đổi sau khi phân tích; hãy phân tích lại."
            )
        if not plan.ready_to_apply:
            raise ValueError("Plan is not ready to apply")
        refs_by_parent = {
            source.parent_id: source.media_pool_item_ref for source in verification.sources
        }

        def refresh_chunk(chunk: ClipChunk) -> ClipChunk:
            if chunk.parent_id not in refs_by_parent:
                raise StalePlanError(
                    "Không tìm lại được Media Pool Item gốc; hãy phân tích lại."
                )
            return replace(
                chunk,
                media_pool_item_ref=refs_by_parent[chunk.parent_id],
            )

        refreshed_plan = replace(
            plan,
            source_snapshots=verification.sources,
            all_chunks=tuple(refresh_chunk(chunk) for chunk in plan.all_chunks),
            ordered_chunks=tuple(refresh_chunk(chunk) for chunk in plan.ordered_chunks),
        )
        result = self._backend.build_timeline(
            refreshed_plan,
            request.target_timeline_id,
            progress,
            cancel_check,
        )
        logger.info(
            "timeline_committed run_id=%s timeline_id=%s items=%d",
            plan.context.run_id,
            result.timeline_id,
            result.appended_count,
        )
        return result

