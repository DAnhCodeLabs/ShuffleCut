"""Application composition root."""

from __future__ import annotations

import logging
import tkinter as tk
from typing import Any, Optional

from .application.controller import AppController
from .application.service import AutomationService
from .infrastructure.logging_setup import configure_logging
from .infrastructure.manifest_store import ManifestStore
from .integration.resolve_backend import ResolveBackend
from .integration.resolve_bootstrap import get_resolve
from .presentation.main_window import MainWindow


def run(injected_resolve: Optional[Any] = None) -> int:
    log_path = configure_logging()
    logger = logging.getLogger(__name__)
    logger.info("application_start internal_resolve=%s", injected_resolve is not None)
    try:
        resolve = get_resolve(injected_resolve)
    except Exception as exc:
        root = tk.Tk()
        root.withdraw()
        from tkinter import messagebox

        messagebox.showerror("ShuffleCut", str(exc), parent=root)
        root.destroy()
        logger.exception("Resolve bootstrap failed")
        return 1

    root = tk.Tk()
    view = MainWindow(root, log_path=log_path)
    service = AutomationService(ResolveBackend(resolve), plan_sink=ManifestStore().save)
    controller = AppController(service, view)
    view.set_controller(controller)
    root.after(0, controller.bootstrap)
    root.mainloop()
    logger.info("application_exit status=normal")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())

