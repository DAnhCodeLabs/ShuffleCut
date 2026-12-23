from __future__ import annotations

import tkinter as tk
import unittest
from dataclasses import replace
from typing import Any, Iterator
from unittest.mock import patch

from shufflecut.application.contracts import (
    ConnectionInfo,
    PreviewRow,
    RunState,
    SourceCollection,
    TimelineOption,
    UiState,
    WarningRow,
)
from shufflecut.application.controller import AppController
from shufflecut.application.service import AutomationService
from shufflecut.domain.planning import create_edit_plan
from shufflecut.integration.resolve_backend import ResolveBackend
from shufflecut.presentation.main_window import MainWindow
from tests.helpers import FakeResolve, context, source

LONG = "Cảnh quay rất dài buổi sáng sớm trên biển, bản dựng cuối cùng số %03d — tiếng Việt.mp4"


def descendants(widget: tk.Misc) -> Iterator[Any]:
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class UiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest("Tk display unavailable: %s" % exc)
        self.addCleanup(self._destroy)

    def _destroy(self) -> None:
        if self.root.winfo_exists():
            self.root.destroy()

    def show(self) -> None:
        self.root.geometry("+10000+10000")
        self.root.update()

    def assert_nothing_is_clipped(self, name: str) -> None:
        self.root.update()
        left, top = self.root.winfo_rootx(), self.root.winfo_rooty()
        right, bottom = left + self.root.winfo_width(), top + self.root.winfo_height()
        for widget in descendants(self.root):
            if not widget.winfo_viewable():
                continue
            text = str(widget.cget("text")) if isinstance(widget, (tk.Label, tk.Button)) else ""
            where = "%s: %s %r" % (name, widget, text)
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            self.assertGreaterEqual(x, left, where)
            self.assertGreaterEqual(y, top, where)
            self.assertLessEqual(x + widget.winfo_width(), right, where)
            self.assertLessEqual(y + widget.winfo_height(), bottom, where)
            if text:
                self.assertLessEqual(widget.winfo_reqwidth(), widget.winfo_width(), where)
                self.assertLessEqual(widget.winfo_reqheight(), widget.winfo_height(), where)
                parent = widget.nametowidget(widget.winfo_parent())
                parent_bottom = parent.winfo_rooty() + parent.winfo_height()
                self.assertLessEqual(y + widget.winfo_height(), parent_bottom, where)
                parent_right = parent.winfo_rootx() + parent.winfo_width()
                self.assertLessEqual(x + widget.winfo_width(), parent_right, where)

    def assert_row_labels_do_not_overlap(self, view: MainWindow) -> None:
        for _row, *labels in view.rows:
            shown = sorted(
                (label.winfo_x(), label.winfo_x() + label.winfo_width())
                for label in labels
                if label.winfo_viewable()
            )
            for before, after in zip(shown, shown[1:], strict=False):
                self.assertLessEqual(before[1], after[0])


class UiLayoutTests(UiTestCase):
    def states(self) -> Iterator[tuple[str, UiState]]:
        plan = create_edit_plan(context(), [source("a", 12), source("b", 12)])
        plan = replace(plan, context=replace(plan.context, target_timeline_name=LONG % 1))
        connection = ConnectionInfo(
            connected=True,
            resolve_version="21.0.3.7",
            project_name=LONG % 2,
            source_folder_name=LONG % 3,
            timelines=(
                TimelineOption("t1", "Timeline 1", "30", True, 0),
                TimelineOption("t2", LONG % 4, "30", False, 2000),
            ),
        )
        rows = tuple(
            PreviewRow(index, LONG % index, "Đoạn 10/12", "1000.0s") for index in range(1991, 2024)
        )
        warnings = tuple(WarningRow(LONG % index, "Dùng FPS Timeline") for index in range(23))
        ready = UiState(
            RunState.READY, connection, "Sẵn sàng", "Chọn một Timeline trống để bắt đầu."
        )
        yield "ready", ready
        yield "no project", replace(
            ready,
            run_state=RunState.NO_PROJECT,
            connection=ConnectionInfo(False),
            status_detail="Kết nối lỗi: " + LONG * 3 % (1, 2, 3),
        )
        planned = replace(
            ready,
            run_state=RunState.PLAN_READY,
            plan=plan,
            preview_rows=rows,
            warnings=warnings,
            status_message="Kế hoạch 2000 đoạn đã sẵn sàng",
            status_detail="Có 23 cảnh báo, hãy xem trước khi ghi.",
        )
        yield "plan", planned
        yield "applying", replace(
            planned,
            run_state=RunState.APPLYING,
            progress_current=1000,
            progress_total=2000,
            status_detail="Không sửa Timeline này và không đóng Resolve cho đến khi xong.",
        )
        yield "success", replace(
            ready,
            run_state=RunState.SUCCESS,
            status_message="Đã ghi 2000 đoạn thành công",
            status_detail="Đã kiểm tra lại toàn bộ Timeline. Hãy tự lưu Project (Ctrl+S).",
        )

    def check_every_state(self, view: MainWindow) -> None:
        self.show()
        for name, state in self.states():
            view._error = None
            view.render(state)
            self.assert_nothing_is_clipped(name)
            self.assert_row_labels_do_not_overlap(view)
            if name == "plan":
                view.apply_button.invoke()
                self.assertEqual(view.apply_button.cget("text"), "Ghi ngay")
                self.assert_nothing_is_clipped("confirm")
                view.log_button.invoke()
                view._select_tab("warnings")
                self.assert_nothing_is_clipped("warnings")
                self.assert_row_labels_do_not_overlap(view)
                view._select_tab("plan")
                view.show_error("Ghi không thành công", ("Lỗi " + LONG % 9 + " ") * 12)
                self.assert_nothing_is_clipped("error")

    def test_every_state_fits_without_scrolling(self) -> None:
        view = MainWindow(self.root)
        view.set_controller(AppController(AutomationService(ResolveBackend(FakeResolve())), view))
        self.check_every_state(view)
        kinds = {widget.winfo_class() for widget in descendants(self.root)}
        self.assertFalse(kinds & {"Scrollbar", "TScrollbar", "Text", "Treeview", "Canvas"})
        self.assertEqual(self.root.resizable(), (False, False))

    def test_layout_holds_at_high_dpi_and_on_a_short_screen(self) -> None:
        for scaling, height in ((2.0, 1080), (7 / 3, 1080), (4 / 3, 640)):
            with self.subTest(scaling=scaling, height=height):
                self.root.destroy()
                self.root = tk.Tk()
                self.root.tk.call("tk", "scaling", scaling)
                with patch.object(tk.Misc, "winfo_screenheight", return_value=height):
                    view = MainWindow(self.root)
                view.set_controller(
                    AppController(AutomationService(ResolveBackend(FakeResolve())), view)
                )
                self.assertGreaterEqual(view.page_size, view.MIN_ROWS)
                self.assertLessEqual(self.root.winfo_reqheight(), height)
                self.check_every_state(view)

    def test_all_rows_of_a_page_are_visible_and_paging_reaches_every_row(self) -> None:
        view = MainWindow(self.root)
        self.show()
        state = next(state for name, state in self.states() if name == "plan")
        view.render(state)
        seen: list[str] = []
        while True:
            self.root.update()
            bottom = view.list_frame.winfo_rooty() + view.list_frame.winfo_height()
            for row, order, *_rest in view.rows:
                if order.winfo_viewable():
                    self.assertLessEqual(row.winfo_rooty() + row.winfo_height(), bottom)
                    seen.append(str(order.cget("text")))
            if str(view.next_button.cget("state")) == "disabled":
                break
            view.next_button.invoke()
        self.assertEqual(seen, [str(row.order) for row in state.preview_rows])

    def test_long_names_keep_their_ending(self) -> None:
        view = MainWindow(self.root)
        shortened = view._fit(LONG % 7, "body", 200, middle=True)
        self.assertTrue(shortened.endswith("Việt.mp4"))
        self.assertIn("…", shortened)

    def test_nonempty_timeline_explains_why_analysis_is_disabled(self) -> None:
        view = MainWindow(self.root)
        self.show()
        view.render(next(self.states())[1])
        view.timeline_var.set(LONG % 4 + " · 2000 clip")
        self.assertEqual(str(view.analyze_button.cget("state")), "disabled")
        self.assertIn("không trống", str(view.status_title.cget("text")))
        view.timeline_var.set("Timeline 1 · Trống")
        self.assertEqual(str(view.analyze_button.cget("state")), "normal")


class UiFlowTests(UiTestCase):
    def test_plan_confirm_cancel_and_write_in_one_window(self) -> None:
        resolve = FakeResolve()
        backend = ResolveBackend(resolve)
        sources = tuple(source("clip-%d" % index, 12) for index in range(60))
        backend.collect_sources = (  # type: ignore[method-assign]
            lambda request, run_id, progress=None: SourceCollection(
                replace(context(request.random_seed or 0), run_id=run_id), sources
            )
        )
        self.root.withdraw()
        view = MainWindow(self.root)
        controller = AppController(AutomationService(backend), view)
        view.set_controller(controller)
        controller.bootstrap()
        view.timeline_var.set("Original · Trống")
        view.analyze_button.invoke()
        self.assertEqual(controller.state.run_state, RunState.PLAN_READY)

        append = resolve.project.media_pool.AppendToTimeline
        calls = 0

        def append_and_click(descriptors: list[dict[str, Any]]) -> object:
            nonlocal calls
            calls += 1
            if calls == 5:
                self.root.after(0, view.apply_button.invoke)
            return append(descriptors)

        resolve.project.media_pool.AppendToTimeline = (  # type: ignore[method-assign]
            append_and_click  # type: ignore[assignment]
        )
        view.apply_button.invoke()
        self.assertEqual(calls, 0, "the first click only asks for confirmation")
        view.log_button.invoke()
        self.assertEqual(view.apply_button.cget("text"), "Ghi vào Timeline")
        view.apply_button.invoke()
        view.apply_button.invoke()
        self.assertEqual(calls, 5)
        self.assertEqual(controller.state.run_state, RunState.PLAN_READY)
        self.assertEqual(resolve.project.original.video_items, [])

        view.apply_button.invoke()
        view.apply_button.invoke()
        self.assertEqual(controller.state.run_state, RunState.SUCCESS)
        self.assertEqual(len(resolve.project.original.video_items), 60)
        self.assertEqual(view.timeline_var.get(), "Original · 120 clip")
        self.assertIn("thành công", str(view.status_title.cget("text")))


if __name__ == "__main__":
    unittest.main()
