"""Load DaVinciResolveScript for internal or external execution."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

from .errors import ResolveUnavailableError


def _resolve_process_is_running() -> bool:
    """Best-effort guard against native scriptapp terminating the Python host."""
    try:
        if sys.platform.startswith("win"):
            completed = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Resolve.exe", "/FO", "CSV", "/NH"],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return '"resolve.exe"' in completed.stdout.lower()
        completed = subprocess.run(
            ["pgrep", "-x", "Resolve" if sys.platform == "darwin" else "resolve"],
            check=False,
            capture_output=True,
            timeout=5,
        )
        return completed.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return True


def _candidate_module_paths() -> list[Path]:
    candidates: list[Path] = []
    configured = os.environ.get("RESOLVE_SCRIPT_API")
    if configured:
        candidates.append(Path(configured) / "Modules")
    if sys.platform.startswith("win"):
        program_data = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
        candidates.append(
            Path(program_data)
            / "Blackmagic Design"
            / "DaVinci Resolve"
            / "Support"
            / "Developer"
            / "Scripting"
            / "Modules"
        )
    elif sys.platform == "darwin":
        candidates.append(
            Path("/Library/Application Support/Blackmagic Design/DaVinci Resolve")
            / "Developer"
            / "Scripting"
            / "Modules"
        )
    else:
        candidates.extend(
            [
                Path("/opt/resolve/Developer/Scripting/Modules"),
                Path("/home/resolve/Developer/Scripting/Modules"),
            ]
        )
    return candidates


def get_resolve(injected_resolve: Optional[Any] = None) -> Any:
    if injected_resolve is not None:
        return injected_resolve
    if not _resolve_process_is_running():
        raise ResolveUnavailableError(
            "Không phát hiện tiến trình DaVinci Resolve. Hãy mở Resolve trước khi chạy công cụ."
        )
    try:
        module = importlib.import_module("DaVinciResolveScript")
    except ImportError:
        for candidate in _candidate_module_paths():
            if candidate.is_dir() and str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
        try:
            module = importlib.import_module("DaVinciResolveScript")
        except ImportError as exc:
            raise ResolveUnavailableError(
                "Không nạp được DaVinciResolveScript. Kiểm tra cài đặt Resolve và biến môi trường."
            ) from exc
    resolve = module.scriptapp("Resolve")
    if resolve is None:
        raise ResolveUnavailableError(
            "Không kết nối được DaVinci Resolve. Hãy mở Resolve và kiểm tra quyền scripting."
        )
    return resolve

