"""Single-screen tkinter view: no scrolling, no dialogs, nothing larger than the window."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
import tkinter as tk
from _tkinter import DONT_WAIT
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any, Callable, Optional

from shufflecut.application.contracts import (
    AnalysisRequest,
    RunState,
    TimelineOption,
    UiState,
)

from .theme import (
    ACCENT,
    ACCENT_HOVER,
    BACKGROUND,
    CONTROL,
    CONTROL_HOVER,
    DISABLED,
    ERROR,
    FONT,
    FONT_STRONG,
    LINE,
    MUTED,
    SUCCESS,
    SURFACE,
    TEXT,
    WARNING,
    app_icon,
    apply_theme,
    use_dark_title_bar,
)

logger = logging.getLogger(__name__)

ELLIPSIS = "…"
RULES = (
    ("1", "Cắt 1 giây ở mỗi đầu clip"),
    ("2", "Bỏ clip còn dưới 5 giây"),
    ("3", "Chia clip dài thành đoạn 10–20 giây"),
    ("4", "Xáo trộn, hai đoạn cùng clip không đứng liền nhau"),
)


class MainWindow:
    WIDTH = 440
    MAX_ROWS = 10
    MIN_ROWS = 4
    ROW_HEIGHT = 28
    SCREEN_MARGIN = 90
    EVENT_SECONDS = 0.05
    BUSY_STATES = frozenset(
        {RunState.BOOTSTRAPPING, RunState.ANALYZING, RunState.APPLYING}
    )

    def __init__(self, root: tk.Tk, log_path: Optional[Path] = None) -> None:
        self.root = root
        self._controller: Optional[Any] = None
        self._state: Optional[UiState] = None
        self._log_path = log_path
        self._timeline_by_label: dict[str, TimelineOption] = {}
        self._page = 0
        self._tab = "plan"
        self._confirming = False
        self._syncing = False
        self._error: Optional[tuple[str, str]] = None
        self._scale = max(1.0, root.winfo_fpixels("1i") / 96)
        self._fonts = {
            "body": tkfont.Font(root, family=FONT, size=-self._px(13)),
            "small": tkfont.Font(root, family=FONT, size=-self._px(12)),
            "strong": tkfont.Font(root, family=FONT_STRONG, size=-self._px(13)),
            "metric": tkfont.Font(root, family=FONT_STRONG, size=-self._px(18)),
            "title": tkfont.Font(root, family=FONT_STRONG, size=-self._px(17)),
        }

        root.title("ShuffleCut")
        apply_theme(root)
        self._icon = app_icon(root)
        root.iconphoto(True, self._icon)
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.bind("<Escape>", lambda _event: self._cancel_confirmation())
        root.option_add("*TCombobox*Listbox.font", self._fonts["body"])

        self.timeline_var = tk.StringVar(root, value="")
        self._inner = self._px(self.WIDTH - 32)
        self._shell = tk.Frame(root, bg=BACKGROUND, padx=self._px(16), pady=self._px(14))
        self._shell.pack(fill="both", expand=True)
        self._build_header()
        self._build_context()
        self._build_metrics()
        self._build_tabs()
        self._build_list()
        self._build_footer()
        self._fit_to_screen()
        self.timeline_var.trace_add("write", self._timeline_changed)
        use_dark_title_bar(root)

    def set_controller(self, controller: Any) -> None:
        self._controller = controller

    @property
    def page_size(self) -> int:
        return len(self.rows)

    def _px(self, value: int) -> int:
        return round(value * self._scale)

    # Layout ---------------------------------------------------------------

    def _label(self, parent: tk.Misc, text: str = "", font: str = "body", **options: Any) -> tk.Label:
        settings: dict[str, Any] = {
            "text": text,
            "bg": parent.cget("bg"),
            "fg": TEXT,
            "font": self._fonts[font],
            "anchor": "w",
            "bd": 0,
            "padx": 0,
            "pady": 0,
        }
        settings.update(options)
        return tk.Label(parent, **settings)

    def _button(self, parent: tk.Misc, text: str, command: Callable[[], None], **options: Any) -> tk.Button:
        settings: dict[str, Any] = {
            "text": text,
            "command": command,
            "font": self._fonts["strong"],
            "relief": "flat",
            "bd": 0,
            "highlightthickness": 0,
            "padx": self._px(12),
            "pady": self._px(5),
            "cursor": "hand2",
        }
        settings.update(options)
        button = tk.Button(parent, **settings)
        self._style_button(button, primary=False)
        button.bind("<Enter>", lambda _event: self._hover(button, True))
        button.bind("<Leave>", lambda _event: self._hover(button, False))
        return button

    @staticmethod
    def _style_button(button: tk.Button, primary: bool, enabled: bool = True) -> None:
        base, hover = (ACCENT, ACCENT_HOVER) if primary else (CONTROL, CONTROL_HOVER)
        if not enabled:
            base = hover = SURFACE
        button._colors = (base, hover)  # type: ignore[attr-defined]
        button.configure(
            state="normal" if enabled else "disabled",
            bg=base,
            fg="#ffffff" if primary else TEXT,
            activebackground=hover,
            activeforeground="#ffffff",
            disabledforeground=DISABLED,
            cursor="hand2" if enabled else "arrow",
        )

    @staticmethod
    def _hover(button: tk.Button, inside: bool) -> None:
        button.configure(bg=button._colors[1 if inside else 0])  # type: ignore[attr-defined]

    def _build_header(self) -> None:
        header = tk.Frame(self._shell, bg=BACKGROUND)
        header.pack(fill="x")
        self._label(header, "ShuffleCut", "title").pack(side="left")
        self._label(header, "cho DaVinci Resolve", "small", fg=MUTED).pack(
            side="left", padx=(self._px(8), 0), pady=(self._px(4), 0)
        )
        self.refresh_button = self._button(header, "Đọc lại", self._refresh)
        self.refresh_button.pack(side="right")

    def _build_context(self) -> None:
        context = tk.Frame(self._shell, bg=BACKGROUND)
        context.pack(fill="x", pady=(self._px(12), 0))
        context.columnconfigure(0, minsize=self._px(88))
        context.columnconfigure(1, weight=1)
        self.project_label = self._context_row(context, 0, "Project")
        self.folder_label = self._context_row(context, 1, "Bin nguồn")
        self._label(context, "Timeline đích", "small", fg=MUTED).grid(row=2, column=0, sticky="w")
        self.timeline_combo = ttk.Combobox(
            context,
            textvariable=self.timeline_var,
            state="readonly",
            style="Dark.TCombobox",
            font=self._fonts["body"],
            width=1,
        )
        self.timeline_combo.grid(row=2, column=1, sticky="ew", pady=(self._px(4), 0))
        self.timeline_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self.timeline_combo.selection_clear()
        )
        self.analyze_button = self._button(self._shell, "Phân tích", self._analyze)
        self.analyze_button.pack(fill="x", pady=(self._px(10), 0))

    def _context_row(self, parent: tk.Frame, row: int, title: str) -> tk.Label:
        self._label(parent, title, "small", fg=MUTED).grid(row=row, column=0, sticky="w")
        value = self._label(parent, "—", "strong")
        value.grid(row=row, column=1, sticky="ew", pady=self._px(2))
        return value

    def _build_metrics(self) -> None:
        metrics = tk.Frame(self._shell, bg=SURFACE, pady=self._px(8))
        metrics.pack(fill="x", pady=(self._px(12), 0))
        self.metric_labels: dict[str, tk.Label] = {}
        for column, (key, title) in enumerate(
            (("sources", "Nguồn"), ("rejected", "Bị loại"), ("outputs", "Đầu ra"), ("duration", "Thời lượng"))
        ):
            metrics.columnconfigure(column, weight=1, uniform="metric")
            cell = tk.Frame(metrics, bg=SURFACE)
            cell.grid(row=0, column=column, sticky="ew", padx=(self._px(12), 0))
            self.metric_labels[key] = self._label(cell, "0", "metric")
            self.metric_labels[key].pack(anchor="w")
            self._label(cell, title, "small", fg=MUTED).pack(anchor="w")

    def _build_tabs(self) -> None:
        bar = tk.Frame(self._shell, bg=BACKGROUND)
        bar.pack(fill="x", pady=(self._px(12), self._px(6)))
        self.tab_buttons: dict[str, tk.Label] = {}
        self._tab_lines: dict[str, tk.Frame] = {}
        for key in ("plan", "warnings"):
            holder = tk.Frame(bar, bg=BACKGROUND)
            holder.pack(side="left", padx=(0, self._px(16)))
            label = self._label(holder, "", "strong", cursor="hand2")
            label.pack()
            line = tk.Frame(holder, bg=BACKGROUND, height=self._px(2))
            line.pack(fill="x", pady=(self._px(3), 0))
            label.bind("<Button-1>", lambda _event, name=key: self._select_tab(name))  # type: ignore[misc]
            self.tab_buttons[key] = label
            self._tab_lines[key] = line
        pager = {"padx": self._px(9), "pady": 0}
        self.next_button = self._button(bar, "›", lambda: self._change_page(1), **pager)
        self.next_button.pack(side="right")
        self.page_label = self._label(bar, "", "small", fg=MUTED, anchor="center", width=7)
        self.page_label.pack(side="right")
        self.previous_button = self._button(bar, "‹", lambda: self._change_page(-1), **pager)
        self.previous_button.pack(side="right")

    def _build_list(self) -> None:
        self.list_frame = tk.Frame(
            self._shell,
            bg=SURFACE,
            width=self._inner,
            height=self._px(self.ROW_HEIGHT) * self.MAX_ROWS,
        )
        self.list_frame.pack(fill="x")
        self.list_frame.pack_propagate(False)
        self.rows: list[tuple[tk.Frame, tk.Label, tk.Label, tk.Label, tk.Label]] = []
        for _index in range(self.MAX_ROWS):
            row = tk.Frame(self.list_frame, bg=SURFACE, height=self._px(self.ROW_HEIGHT))
            row.pack(fill="x")
            row.pack_propagate(False)
            tk.Frame(row, bg=LINE, height=1).pack(side="bottom", fill="x")
            order = self._label(row, "", "small", fg=MUTED)
            name = self._label(row, "", "body")
            kind = self._label(row, "", "small", fg=MUTED, anchor="e")
            duration = self._label(row, "", "body", anchor="e")
            self.rows.append((row, order, name, kind, duration))
        self.message_frame = tk.Frame(
            self.list_frame, bg=SURFACE, padx=self._px(14), pady=self._px(12)
        )
        self.message_title = self._label(self.message_frame, "", "strong")
        self.message_title.pack(anchor="w")
        self.message_body = self._label(
            self.message_frame, "", "body", justify="left", fg=TEXT
        )
        self.message_body.pack(anchor="w", pady=(self._px(6), 0))

    def _build_footer(self) -> None:
        track = tk.Frame(self._shell, bg=LINE, height=self._px(3))
        track.pack(fill="x", pady=(self._px(14), 0))
        self.progress_bar = tk.Frame(track, bg=ACCENT)
        status = tk.Frame(
            self._shell, bg=BACKGROUND, width=self._inner, height=self._px(58)
        )
        status.pack(fill="x", pady=(self._px(8), 0))
        status.pack_propagate(False)
        self.status_title = self._label(status, "", "strong")
        self.status_title.pack(anchor="w")
        self.status_detail = self._label(status, "", "small", fg=MUTED, justify="left")
        self.status_detail.pack(anchor="w", pady=(self._px(2), 0))
        actions = tk.Frame(self._shell, bg=BACKGROUND)
        actions.pack(fill="x", pady=(self._px(6), 0))
        actions.columnconfigure(0, weight=1, uniform="action")
        actions.columnconfigure(1, weight=2, uniform="action")
        self.log_button = self._button(actions, "Mở log", self._secondary_action)
        self.log_button.grid(row=0, column=0, sticky="ew", padx=(0, self._px(8)))
        self.apply_button = self._button(actions, "Ghi vào Timeline", self._primary_action)
        self.apply_button.grid(row=0, column=1, sticky="ew")

    def _fit_to_screen(self) -> None:
        """Size the window from its content and drop rows on short screens."""
        self.root.update_idletasks()
        limit = self.root.winfo_screenheight() - self._px(self.SCREEN_MARGIN)
        while self._shell.winfo_reqheight() > limit and len(self.rows) > self.MIN_ROWS:
            self.rows.pop()[0].destroy()
            self.list_frame.configure(height=self._px(self.ROW_HEIGHT) * len(self.rows))
            self.root.update_idletasks()
        self.root.geometry("%dx%d" % (self._px(self.WIDTH), self._shell.winfo_reqheight()))
        self.root.resizable(False, False)

    # Commands -------------------------------------------------------------

    def _timeline_changed(self, *_: object) -> None:
        if self._syncing:
            return
        self._page = 0
        self._confirming = False
        self._error = None
        if self._controller is not None:
            self._controller.timeline_changed()
        self._draw()

    def _selected_timeline(self) -> Optional[TimelineOption]:
        return self._timeline_by_label.get(self.timeline_var.get())

    def _analyze(self) -> None:
        timeline = self._selected_timeline()
        if self._controller is None or self._state is None or timeline is None:
            return
        self._page = 0
        self._tab = "plan"
        self._controller.analyze(
            AnalysisRequest(timeline.timeline_id, self._state.connection.source_folder_id)
        )

    def _primary_action(self) -> None:
        if self._controller is None or self._state is None:
            return
        if self._state.run_state == RunState.APPLYING:
            self._controller.cancel_apply()
        elif self._confirming:
            self._confirming = False
            self._controller.apply()
        elif self._state.run_state == RunState.PLAN_READY:
            self._confirming = True
            self._draw()

    def _secondary_action(self) -> None:
        if self._confirming:
            self._cancel_confirmation()
        else:
            self._open_log()

    def _cancel_confirmation(self) -> None:
        if self._confirming:
            self._confirming = False
            self._draw()

    def _refresh(self) -> None:
        self.timeline_var.set("")
        if self._controller is not None:
            self._controller.refresh_connection()

    def _select_tab(self, name: str) -> None:
        self._tab = name
        self._page = 0
        self._error = None
        self._draw()

    def _change_page(self, delta: int) -> None:
        self._page += delta
        self._draw()

    def _open_log(self) -> None:
        if self._log_path is None or not self._log_path.exists():
            self.show_error("Chưa có file log", "File log chưa được tạo trong phiên này.")
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(self._log_path))
            else:
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([opener, str(self._log_path)])
        except OSError as exc:
            logger.exception("log_open_failed path=%s", self._log_path)
            self.show_error("Không mở được file log", "%s\n%s" % (exc, self._log_path))

    def _on_close(self) -> None:
        if self._state is not None and self._state.run_state in self.BUSY_STATES:
            self.status_detail.configure(
                text="Chưa thể đóng khi đang xử lý. Nếu đang ghi, bấm Hủy ghi trước.",
                fg=WARNING,
            )
            return
        logger.info("window_close")
        self.root.destroy()

    # Rendering ------------------------------------------------------------

    def render(self, state: UiState) -> None:
        current = self._selected_timeline()
        self._state = state
        if state.run_state in self.BUSY_STATES:
            self._error = None
            self._confirming = False
        self._set_timelines(
            state.connection.timelines, current.timeline_id if current is not None else ""
        )
        self._draw()
        if state.run_state in self.BUSY_STATES:
            self._handle_pending_events()
        else:
            self.root.update_idletasks()

    def _handle_pending_events(self) -> None:
        """Keep the window alive while Resolve calls run on this same thread.

        Every command except cancelling is disabled while busy. Unlike Tk's update(), this
        gives up after a moment, so a flood of paint events can never stall the write.
        """
        self.root.update_idletasks()
        deadline = time.monotonic() + self.EVENT_SECONDS
        while time.monotonic() < deadline and self.root.tk.dooneevent(DONT_WAIT):
            pass

    def show_error(self, title: str, message: str) -> None:
        logger.error("ui_error title=%r message=%r", title, message)
        self._error = (title, message)
        self._draw()

    def _set_timelines(self, timelines: tuple[TimelineOption, ...], previous_id: str) -> None:
        by_label: dict[str, TimelineOption] = {}
        selected = ""
        for timeline in timelines:
            label = "%s · %s" % (
                timeline.name,
                "Trống" if timeline.is_empty else "%d clip" % timeline.item_count,
            )
            if label in by_label:
                label = "%s · %s" % (label, timeline.timeline_id[-6:])
            by_label[label] = timeline
            if timeline.timeline_id == previous_id:
                selected = label
        if by_label == self._timeline_by_label:
            return
        self._timeline_by_label = by_label
        self.timeline_combo.configure(values=tuple(by_label))
        # Only the label changed (for example "Trống" became "36 clip"), not the choice.
        self._show_choice(selected)

    def _show_choice(self, text: str) -> None:
        self._syncing = True
        try:
            self.timeline_var.set(text)
        finally:
            self._syncing = False

    def _draw(self) -> None:
        state = self._state
        if state is None:
            return
        connection = state.connection
        if self._selected_timeline() is None:
            self._show_choice("Chọn Timeline…" if connection.timelines else "Chưa có Timeline")
        value_width = self._inner - self._px(88)
        self.project_label.configure(
            text=self._fit(connection.project_name or "—", "strong", value_width)
        )
        self.folder_label.configure(
            text=self._fit(connection.source_folder_name or "—", "strong", value_width)
        )
        plan = state.plan
        values = ("0", "0", "0", "0:00")
        if plan is not None:
            values = (
                str(plan.summary.source_count),
                str(plan.summary.rejected_count),
                str(plan.summary.output_count),
                self._format_duration(
                    plan.summary.estimated_timeline_frames
                    / float(plan.context.timeline_fps.fraction)
                ),
            )
        for label, value in zip(self.metric_labels.values(), values, strict=True):
            label.configure(text=value)
        self._draw_list(state)
        self._draw_status(state)
        self._draw_controls(state)

    def _draw_list(self, state: UiState) -> None:
        warnings = state.warnings
        if self._tab == "warnings" and not warnings:
            self._tab = "plan"
        for key, text in (
            ("plan", "Kế hoạch"),
            ("warnings", "Cảnh báo (%d)" % len(warnings) if warnings else "Cảnh báo"),
        ):
            active = key == self._tab
            enabled = key == "plan" or bool(warnings)
            self.tab_buttons[key].configure(
                text=text, fg=TEXT if active else MUTED if enabled else DISABLED
            )
            self._tab_lines[key].configure(bg=ACCENT if active else BACKGROUND)

        entries: list[tuple[str, str, str, str]]
        if self._tab == "warnings":
            entries = [("", row.name, row.reason, "") for row in warnings]
        else:
            entries = [
                (str(row.order), row.source_name, row.kind, row.duration)
                for row in state.preview_rows
            ]
        pages = max(1, -(-len(entries) // self.page_size))
        self._page = min(max(0, self._page), pages - 1)
        self.page_label.configure(text="%d/%d" % (self._page + 1, pages) if pages > 1 else "")
        self._style_button(self.previous_button, False, self._page > 0)
        self._style_button(self.next_button, False, self._page + 1 < pages)
        if pages == 1:
            for button in (self.previous_button, self.next_button):
                button.configure(bg=BACKGROUND, disabledforeground=BACKGROUND)

        if self._error is not None:
            self._show_message(self._error[0], self._error[1], ERROR)
        elif not entries:
            self._show_message(
                "Cách ShuffleCut dựng video",
                "\n".join("%s.  %s" % rule for rule in RULES),
                TEXT,
            )
        else:
            self.message_frame.place_forget()
        first = self._page * self.page_size
        visible = [] if self._error is not None else entries[first : first + self.page_size]
        for index, (row, order, name, kind, duration) in enumerate(self.rows):
            name.place_forget()
            for label in (order, kind, duration):
                label.pack_forget()
            row.winfo_children()[0].configure(  # type: ignore[call-arg]
                bg=LINE if index < len(visible) else SURFACE
            )
            if index >= len(visible):
                continue
            entry = visible[index]
            pad = self._px(12)
            order_width = self._px(30) if entry[0] else 0
            duration_width = self._px(52) if entry[3] else 0
            kind_width = self._fonts["small"].measure(entry[2])
            if order_width:
                order.configure(text=entry[0])
                order.pack(side="left", padx=(pad, 0))
            if duration_width:
                duration.configure(text=entry[3])
                duration.pack(side="right", padx=(0, pad))
            kind.configure(text=entry[2])
            kind.pack(side="right", padx=(self._px(8), self._px(14) if duration_width else pad))
            name_left = pad if not order_width else pad + self._px(30)
            used = name_left + pad + kind_width + self._px(8)
            if duration_width:
                used += self._px(14) + self._fonts["body"].measure(entry[3])
            name.configure(text=self._fit(entry[1], "body", self._inner - used, middle=True))
            name.place(x=name_left, rely=0.5, y=-1, anchor="w")

    def _show_message(self, title: str, body: str, color: str) -> None:
        width = self._inner - self._px(28)
        line_height = self._fonts["body"].metrics("linespace")
        available = self._px(self.ROW_HEIGHT) * self.page_size - self._px(24)
        lines = max(1, (available - self._px(6)) // line_height - 1)
        if color == TEXT and body.count("\n") >= lines:
            # The rules speak for themselves; on a very short screen they need the title's room.
            self.message_title.pack_forget()
            lines += 1
        else:
            self.message_title.pack(anchor="w", before=self.message_body)
        self.message_title.configure(text=self._fit(title, "strong", width), fg=color)
        self.message_body.configure(text=self._wrap(body, "body", width, lines))
        self.message_frame.place(x=0, y=0, relwidth=1, relheight=1)
        self.message_frame.lift()

    def _draw_status(self, state: UiState) -> None:
        run_state = state.run_state
        title, detail = state.status_message, state.status_detail
        color = TEXT
        timeline = self._selected_timeline()
        if self._confirming and state.plan is not None:
            title = "Ghi %d đoạn vào “%s”?" % (
                state.plan.summary.output_count,
                state.plan.context.target_timeline_name,
            )
            detail = "Timeline phải trống. Tool không tự lưu Project."
            color = WARNING
        elif self._error is not None:
            title, color = self._error[0], ERROR
            detail = "Xem chi tiết ở khung phía trên hoặc bấm Mở log."
        elif run_state == RunState.READY and timeline is not None:
            if timeline.is_empty:
                detail = "Chọn bin nguồn trong Media Pool rồi bấm Phân tích."
            else:
                title = "Timeline này không trống"
                detail = "Đang có %d clip. Hãy chọn một Timeline trống." % timeline.item_count
                color = WARNING
        elif run_state == RunState.SUCCESS:
            color = SUCCESS
        elif run_state in {RunState.NO_PROJECT, RunState.NO_TIMELINE, RunState.PLAN_STALE}:
            color = WARNING
        elif run_state in {RunState.FAILED, RunState.PLAN_INVALID}:
            color = ERROR
        self.status_title.configure(text=self._fit(title, "strong", self._inner), fg=color)
        self.status_detail.configure(
            text=self._wrap(detail, "small", self._inner, 2), fg=MUTED
        )
        fraction = 0.0
        if run_state in self.BUSY_STATES and state.progress_total:
            fraction = min(1.0, state.progress_current / state.progress_total)
        if fraction:
            self.progress_bar.place(x=0, y=0, relheight=1, relwidth=fraction)
        else:
            self.progress_bar.place_forget()

    def _draw_controls(self, state: UiState) -> None:
        run_state = state.run_state
        busy = run_state in self.BUSY_STATES
        applying = run_state == RunState.APPLYING
        ready = run_state == RunState.PLAN_READY
        timeline = self._selected_timeline()
        can_analyze = (
            state.connection.connected
            and timeline is not None
            and timeline.is_empty
            and not busy
            and not self._confirming
        )
        self.timeline_combo.configure(
            state="readonly" if state.connection.timelines and not busy else "disabled"
        )
        self._style_button(self.refresh_button, False, not busy)
        self._style_button(self.analyze_button, can_analyze and not ready, can_analyze)
        self._style_button(self.apply_button, ready, ready or applying)
        self._style_button(self.log_button, False, self._confirming or self._log_path is not None)
        self.apply_button.configure(
            text="Hủy ghi" if applying else "Ghi ngay" if self._confirming else "Ghi vào Timeline"
        )
        self.log_button.configure(text="Quay lại" if self._confirming else "Mở log")

    # Text fitting ---------------------------------------------------------

    def _fit(self, text: str, font: str, width: int, middle: bool = False) -> str:
        """Shorten one line to a pixel width; `middle` keeps the end of a file name."""
        measure = self._fonts[font].measure
        text = " ".join(text.split())
        if measure(text) <= width:
            return text
        tail = text[-9:] if middle and len(text) > 18 else ""
        head = text[: len(text) - len(tail)]
        while head and measure(head + ELLIPSIS + tail) > width:
            head = head[:-1]
        return head.rstrip() + ELLIPSIS + tail

    def _wrap(self, text: str, font: str, width: int, max_lines: int) -> str:
        measure = self._fonts[font].measure
        lines: list[str] = []
        for paragraph in text.splitlines():
            line = ""
            for word in paragraph.split(" "):
                while measure(word) > width:
                    cut = len(word)
                    while cut > 1 and measure(word[:cut]) > width:
                        cut -= 1
                    if line:
                        lines.append(line)
                        line = ""
                    lines.append(word[:cut])
                    word = word[cut:]
                candidate = "%s %s" % (line, word) if line else word
                if measure(candidate) > width:
                    lines.append(line)
                    line = word
                else:
                    line = candidate
            lines.append(line)
        if len(lines) > max_lines:
            rest = " ".join(lines[max_lines - 1 :])
            lines = [*lines[: max_lines - 1], self._fit(rest, font, width)]
        return "\n".join(lines)

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = max(0, round(seconds))
        hours, remainder = divmod(total, 3600)
        minutes, rest = divmod(remainder, 60)
        return "%d:%02d:%02d" % (hours, minutes, rest) if hours else "%d:%02d" % (minutes, rest)
