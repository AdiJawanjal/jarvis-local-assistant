"""Structured logging with rotating file output and live UI subscription."""

from __future__ import annotations

import logging
from collections import deque
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock
from typing import Callable

LogCallback = Callable[[str, str, str], None]  # (timestamp, level, formatted_message)


class _UIBroadcastHandler(logging.Handler):
    """Keeps recent log records in memory and forwards them to subscribed UI callbacks."""

    def __init__(self, maxlen: int = 500) -> None:
        super().__init__()
        self._buffer: deque[tuple[str, str, str]] = deque(maxlen=maxlen)
        self._subscribers: list[LogCallback] = []
        self._lock = Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ts = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")
            level = record.levelname
            msg = self.format(record)
            entry = (ts, level, msg)
            with self._lock:
                self._buffer.append(entry)
                subscribers = list(self._subscribers)
            for callback in subscribers:
                try:
                    callback(ts, level, msg)
                except Exception:
                    pass
        except Exception:
            self.handleError(record)

    def subscribe(self, callback: LogCallback) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: LogCallback) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def history(self) -> list[tuple[str, str, str]]:
        with self._lock:
            return list(self._buffer)


_ui_handler = _UIBroadcastHandler()
_configured = False


def setup_logging(logs_dir: Path, level: str = "INFO") -> logging.Logger:
    """Configure root `jarvis` logger with console, rotating file, and UI buffer."""
    global _configured
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "jarvis.log"

    root_logger = logging.getLogger("jarvis")
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root_logger.setLevel(numeric_level)

    if _configured:
        return root_logger

    file_fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    console_fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    ui_fmt = logging.Formatter("%(name)s: %(message)s")

    file_handler = RotatingFileHandler(
        log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(file_fmt)
    file_handler.setLevel(logging.DEBUG)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(console_fmt)
    console_handler.setLevel(numeric_level)

    _ui_handler.setFormatter(ui_fmt)
    _ui_handler.setLevel(logging.INFO)

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    root_logger.addHandler(_ui_handler)
    root_logger.propagate = False

    _configured = True
    root_logger.info("Logging initialized -> %s", log_file)
    return root_logger


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced child logger under `jarvis`."""
    return logging.getLogger(f"jarvis.{name}")


def subscribe_logs(callback: LogCallback) -> None:
    _ui_handler.subscribe(callback)


def unsubscribe_logs(callback: LogCallback) -> None:
    _ui_handler.unsubscribe(callback)


def get_recent_logs() -> list[tuple[str, str, str]]:
    return _ui_handler.history()
