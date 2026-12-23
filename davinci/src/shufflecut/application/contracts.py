"""Application-facing contracts for Resolve integration and UI state."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional, Protocol, Tuple

from shufflecut.domain.models import EditPlan, ProjectContext, SourceClipSnapshot

ProgressCallback = Callable[[str, int, int], None]
CancelCheck = Callable[[], bool]


class ApplyCancelled(RuntimeError):
    """The operator stopped the write and every created item was removed."""


@dataclass(frozen=True)
class AnalysisRequest:
    target_timeline_id: str
    source_folder_id: str
    random_seed: Optional[int] = None


@dataclass(frozen=True)
class TimelineOption:
    timeline_id: str
    name: str
    fps_text: str
    is_empty: bool
    item_count: int


@dataclass(frozen=True)
class ConnectionInfo:
    connected: bool
    resolve_version: str = ""
    product_name: str = ""
    project_id: str = ""
    project_name: str = ""
    source_folder_id: str = ""
    source_folder_name: str = ""
    timelines: Tuple[TimelineOption, ...] = ()
    message: str = ""


@dataclass(frozen=True)
class SourceCollection:
    context: ProjectContext
    sources: Tuple[SourceClipSnapshot, ...]


@dataclass(frozen=True)
class BuildResult:
    success: bool
    timeline_name: str
    timeline_id: str
    appended_count: int
    message: str
    warnings: Tuple[str, ...] = ()


class AutomationBackend(Protocol):
    def connect(self) -> ConnectionInfo:
        ...

    def collect_sources(
        self,
        request: AnalysisRequest,
        run_id: str,
        progress: Optional[ProgressCallback] = None,
    ) -> SourceCollection:
        ...

    def build_timeline(
        self,
        plan: EditPlan,
        target_timeline_id: str,
        progress: Optional[ProgressCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ) -> BuildResult:
        ...


class RunState(str, Enum):
    BOOTSTRAPPING = "bootstrapping"
    NO_PROJECT = "no_project"
    NO_TIMELINE = "no_timeline"
    READY = "ready"
    ANALYZING = "analyzing"
    PLAN_INVALID = "plan_invalid"
    PLAN_READY = "plan_ready"
    PLAN_STALE = "plan_stale"
    APPLYING = "applying"
    SUCCESS = "success"
    FAILED = "failed"


@dataclass(frozen=True)
class PreviewRow:
    order: int
    source_name: str
    kind: str
    duration: str


@dataclass(frozen=True)
class WarningRow:
    name: str
    reason: str


@dataclass(frozen=True)
class UiState:
    run_state: RunState
    connection: ConnectionInfo
    status_message: str
    status_detail: str = ""
    progress_current: int = 0
    progress_total: int = 0
    plan: Optional[EditPlan] = None
    preview_rows: Tuple[PreviewRow, ...] = ()
    warnings: Tuple[WarningRow, ...] = ()

