"""UI state machine and application command guards."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Optional, Protocol

from .contracts import (
    AnalysisRequest,
    ApplyCancelled,
    ConnectionInfo,
    RunState,
    UiState,
)
from .presenter import preview_rows, warning_rows
from .service import AutomationService, StalePlanError

logger = logging.getLogger(__name__)


class ApplicationView(Protocol):
    def render(self, state: UiState) -> None:
        ...

    def show_error(self, title: str, message: str) -> None:
        ...


class AppController:
    def __init__(self, service: AutomationService, view: ApplicationView) -> None:
        self._service = service
        self._view = view
        self._last_request: Optional[AnalysisRequest] = None
        self._cancel_requested = False
        self._state = UiState(
            run_state=RunState.BOOTSTRAPPING,
            connection=ConnectionInfo(False),
            status_message="Đang đọc Project…",
        )

    @property
    def state(self) -> UiState:
        return self._state

    def _set_state(self, **changes: Any) -> None:
        self._state = replace(self._state, **changes)
        self._view.render(self._state)

    def bootstrap(self) -> None:
        logger.info("connection_refresh started=true")
        connection = self._service.connect()
        if connection.connected and connection.timelines:
            state = RunState.READY
            message = "Sẵn sàng"
            detail = "Chọn một Timeline trống để bắt đầu."
        elif connection.connected:
            state = RunState.NO_TIMELINE
            message = "Project chưa có Timeline"
            detail = "Tạo một Timeline trống trong Resolve rồi bấm Đọc lại."
        else:
            state = RunState.NO_PROJECT
            message = "Chưa đọc được Project"
            detail = connection.message or "Mở một Project trong Resolve rồi bấm Đọc lại."
        self._set_state(
            run_state=state,
            connection=connection,
            status_message=message,
            status_detail=detail,
        )
        logger.info(
            "connection_result connected=%s version=%s product=%s project=%s message=%s",
            connection.connected,
            connection.resolve_version,
            connection.product_name,
            connection.project_name,
            connection.message,
        )

    def refresh_connection(self) -> None:
        self._set_state(
            run_state=RunState.BOOTSTRAPPING,
            status_message="Đang đọc Project…",
            status_detail="",
            plan=None,
            preview_rows=(),
            warnings=(),
        )
        self.bootstrap()

    def analyze(self, request: AnalysisRequest) -> None:
        if self._state.run_state not in {
            RunState.READY,
            RunState.PLAN_INVALID,
            RunState.PLAN_READY,
            RunState.PLAN_STALE,
            RunState.SUCCESS,
            RunState.FAILED,
        }:
            return
        # The operator may have selected another bin since the last read, so the folder shown
        # is always the folder that gets analyzed.
        connection = self._refreshed_connection()
        request = replace(request, source_folder_id=connection.source_folder_id)
        self._last_request = request
        logger.info(
            "analyze_requested target_timeline_id=%s source_folder_id=%s shuffle=automatic",
            request.target_timeline_id,
            request.source_folder_id,
        )
        self._set_state(
            run_state=RunState.ANALYZING,
            connection=connection,
            status_message="Đang phân tích…",
            status_detail="Đọc media, cắt và xáo trộn. Chưa ghi gì vào Timeline.",
            progress_current=0,
            progress_total=0,
            plan=None,
            preview_rows=(),
            warnings=(),
        )
        try:
            plan = self._service.analyze(request, self._progress)
            state = RunState.PLAN_READY if plan.ready_to_apply else RunState.PLAN_INVALID
            warnings = warning_rows(plan)
            if not plan.ready_to_apply:
                message = "Không có clip nào dùng được"
                detail = "Mọi clip trong bin đều bị loại. Xem tab Cảnh báo."
            else:
                message = "Kế hoạch %d đoạn đã sẵn sàng" % plan.summary.output_count
                detail = (
                    "Có %d cảnh báo, hãy xem trước khi ghi." % len(warnings)
                    if warnings
                    else "Không có cảnh báo trong dữ liệu nguồn."
                )
            self._set_state(
                run_state=state,
                status_message=message,
                status_detail=detail,
                plan=plan,
                preview_rows=preview_rows(plan),
                warnings=warnings,
                progress_current=1,
                progress_total=1,
            )
        except Exception as exc:
            logger.exception("analyze_failed error_type=%s", type(exc).__name__)
            self._set_state(
                run_state=RunState.PLAN_INVALID,
                status_message="Phân tích không thành công",
                status_detail="",
            )
            self._view.show_error("Không thể tạo kế hoạch", str(exc))

    def apply(self) -> None:
        plan = self._state.plan
        request = self._last_request
        if self._state.run_state != RunState.PLAN_READY or plan is None or request is None:
            return
        logger.info(
            "apply_requested run_id=%s digest=%s target_timeline_id=%s items=%d",
            plan.context.run_id,
            plan.plan_digest,
            request.target_timeline_id,
            len(plan.ordered_chunks),
        )
        self._cancel_requested = False
        self._set_state(
            run_state=RunState.APPLYING,
            status_message="Đang ghi…",
            status_detail="Không sửa Timeline này và không đóng Resolve cho đến khi xong.",
            progress_current=0,
            progress_total=max(1, len(plan.ordered_chunks)),
        )
        try:
            result = self._service.apply(
                request, plan, self._progress, lambda: self._cancel_requested
            )
            self._set_state(
                run_state=RunState.SUCCESS,
                connection=self._refreshed_connection(),
                status_message="Đã ghi %d đoạn thành công" % result.appended_count,
                status_detail="Đã kiểm tra lại toàn bộ Timeline. Hãy tự lưu Project (Ctrl+S).",
                plan=None,
                preview_rows=(),
                warnings=(),
            )
        except ApplyCancelled:
            logger.info("apply_stopped_by_operator run_id=%s", plan.context.run_id)
            self._set_state(
                run_state=RunState.PLAN_READY,
                status_message="Đã hủy ghi",
                status_detail="Timeline đã được hoàn tác về trạng thái trống.",
                progress_current=0,
            )
        except StalePlanError as exc:
            logger.warning("apply_stale run_id=%s message=%s", plan.context.run_id, exc)
            self._set_state(
                run_state=RunState.PLAN_STALE,
                status_message="Kế hoạch đã cũ",
                status_detail="Bấm Phân tích để tạo kế hoạch mới.",
            )
            self._view.show_error("Kế hoạch đã cũ", str(exc))
        except Exception as exc:
            logger.exception(
                "apply_failed run_id=%s error_type=%s",
                plan.context.run_id,
                type(exc).__name__,
            )
            self._set_state(
                run_state=RunState.FAILED,
                status_message="Ghi không thành công",
                status_detail="",
            )
            self._view.show_error("Ghi không thành công", str(exc))

    def cancel_apply(self) -> None:
        if self._state.run_state == RunState.APPLYING and not self._cancel_requested:
            self._cancel_requested = True
            self._set_state(status_message="Đang dừng và hoàn tác…", status_detail="")

    def _refreshed_connection(self) -> ConnectionInfo:
        """The target is no longer empty after a write, so the list must be re-read."""
        connection = self._service.connect()
        return connection if connection.connected else self._state.connection

    def timeline_changed(self) -> None:
        """A plan belongs to one Timeline, so choosing another discards it."""
        if self._state.run_state in {
            RunState.READY,
            RunState.PLAN_INVALID,
            RunState.PLAN_READY,
            RunState.PLAN_STALE,
            RunState.SUCCESS,
            RunState.FAILED,
        }:
            self._set_state(
                run_state=RunState.READY,
                status_message="Sẵn sàng",
                status_detail="Chọn một Timeline trống để bắt đầu.",
                plan=None,
                preview_rows=(),
                warnings=(),
            )

    def _progress(self, phase: str, current: int, total: int) -> None:
        self._set_state(
            status_message=(
                "Đang dừng và hoàn tác…"
                if self._cancel_requested
                else "%s %d/%d…" % (phase, current, total)
            ),
            progress_current=current,
            progress_total=total,
        )

