"""Persistent UTF-8 application logging without native object representations."""

from __future__ import annotations

import logging
import platform
import sys
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .paths import app_data_dir

MAX_LOG_BYTES = 2_000_000
LOG_BACKUPS = 2


def configure_logging(directory: Path | None = None) -> Path:
    target_dir = directory or (app_data_dir() / "logs")
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / "shufflecut.log"
    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03d %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = RotatingFileHandler(
        log_path, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    stream_handler = logging.StreamHandler()
    file_handler.setFormatter(formatter)
    stream_handler.setFormatter(formatter)
    logging.basicConfig(
        level=logging.INFO,
        handlers=[file_handler, stream_handler],
        force=True,
    )
    logging.getLogger(__name__).info(
        "session_started session_id=%s python=%s platform=%s log_path=%s",
        uuid.uuid4(),
        platform.python_version(),
        sys.platform,
        log_path,
    )
    return log_path

