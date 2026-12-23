"""Concrete application backend composed from Resolve read/write adapters."""

from __future__ import annotations

import logging
from typing import Any, Optional

from shufflecut.application.contracts import (
    AnalysisRequest,
    BuildResult,
    CancelCheck,
    ConnectionInfo,
    ProgressCallback,
    SourceCollection,
)
from shufflecut.domain.models import EditPlan

from .resolve_context import (
    current_folder,
    current_project,
    iter_timelines,
    stable_id,
    timeline_option,
)
from .source_collector import ResolveSourceCollector
from .timeline_builder import ResolveTimelineBuilder

logger = logging.getLogger(__name__)


class ResolveBackend:
    def __init__(self, resolve: Any) -> None:
        self._resolve = resolve
        self._collector = ResolveSourceCollector(resolve)
        self._builder = ResolveTimelineBuilder(resolve)

    def connect(self) -> ConnectionInfo:
        try:
            project = current_project(self._resolve)
            folder = current_folder(project)
            timelines = tuple(timeline_option(item) for item in iter_timelines(project))
            return ConnectionInfo(
                connected=True,
                resolve_version=str(self._resolve.GetVersionString() or ""),
                product_name=str(self._resolve.GetProductName() or "DaVinci Resolve"),
                project_id=stable_id(project, str(project.GetName() or "")),
                project_name=str(project.GetName() or "Untitled Project"),
                source_folder_id=stable_id(folder, str(folder.GetName() or "")),
                source_folder_name=str(folder.GetName() or "Media Pool"),
                timelines=timelines,
                message=(
                    "Đã kết nối."
                    if timelines
                    else "Project chưa có Timeline. Hãy tạo Timeline trong Resolve trước."
                ),
            )
        except Exception as exc:
            logger.exception("resolve_connection_failed error_type=%s", type(exc).__name__)
            return ConnectionInfo(connected=False, message="Kết nối lỗi: %s" % exc)

    def collect_sources(
        self,
        request: AnalysisRequest,
        run_id: str,
        progress: Optional[ProgressCallback] = None,
    ) -> SourceCollection:
        return self._collector.collect(request, run_id, progress)

    def build_timeline(
        self,
        plan: EditPlan,
        target_timeline_id: str,
        progress: Optional[ProgressCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ) -> BuildResult:
        return self._builder.build(plan, target_timeline_id, progress, cancel_check)

