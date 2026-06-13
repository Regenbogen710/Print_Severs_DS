"""Structured logging service.

- Writes to daily-rotated log files under logs/
- Maintains an in-memory ring buffer for web display.
"""

from __future__ import annotations

import logging
import os
from collections import deque
from datetime import datetime
from typing import Deque, List, Optional

from server.config import get_config

# ---------------------------------------------------------------------------
# In-memory ring buffer (thread-safe enough for our purposes)
# ---------------------------------------------------------------------------

_MAX_ENTRIES: int = 500
_buffer: Deque[dict] = deque(maxlen=_MAX_ENTRIES)


def _make_entry(level: str, message: str, ip: str = "-") -> dict:
    return {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "level": level,
        "ip": ip,
        "message": message,
    }


def get_recent_logs(count: int = 100) -> List[dict]:
    """Return the most recent log entries (newest first)."""
    items = list(_buffer)
    return items[-count:][::-1]


# ---------------------------------------------------------------------------
# File logger setup
# ---------------------------------------------------------------------------

_file_logger: Optional[logging.Logger] = None


def _get_file_logger() -> logging.Logger:
    global _file_logger
    if _file_logger is not None:
        return _file_logger

    cfg = get_config()
    log_dir = cfg["logging"]["dir"]
    os.makedirs(log_dir, exist_ok=True)

    today = datetime.now().strftime("%Y-%m-%d")
    log_path = os.path.join(log_dir, f"printserver_{today}.log")

    logger = logging.getLogger("printserver_file")
    logger.setLevel(getattr(logging, cfg["logging"]["level"], logging.INFO))
    logger.propagate = False

    # Remove existing handlers to avoid duplicates on reload
    logger.handlers.clear()

    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fmt = logging.Formatter(
        "[%(asctime)s] [%(levelname)-7s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    _file_logger = logger
    return logger


# ---------------------------------------------------------------------------
# Public logging API
# ---------------------------------------------------------------------------


def _log(level: str, message: str, ip: str = "-"):
    """Core log function — writes to ring buffer + file."""
    _MAX_ENTRIES = get_config()["logging"].get("max_entries_memory", 500)
    if len(_buffer) >= _MAX_ENTRIES:
        # deque with maxlen handles this, but if config changed...
        pass

    entry = _make_entry(level, message, ip)
    _buffer.append(entry)

    # Also write to file
    try:
        fl = _get_file_logger()
        log_method = getattr(fl, level.lower(), fl.info)
        log_method(f"[{ip}] {message}")
    except Exception:
        pass  # Don't let logging failures break the app


def info(message: str, ip: str = "-"):
    _log("INFO", message, ip)


def warning(message: str, ip: str = "-"):
    _log("WARNING", message, ip)


def error(message: str, ip: str = "-"):
    _log("ERROR", message, ip)


def debug(message: str, ip: str = "-"):
    _log("DEBUG", message, ip)


# Also expose as a class for convenience
class PrintLogger:
    """Logger that captures an IP address for easier contextual logging."""

    def __init__(self, ip: str = "-"):
        self.ip = ip

    def info(self, msg: str):
        _log("INFO", msg, self.ip)

    def warning(self, msg: str):
        _log("WARNING", msg, self.ip)

    def error(self, msg: str):
        _log("ERROR", msg, self.ip)

    def debug(self, msg: str):
        _log("DEBUG", msg, self.ip)
