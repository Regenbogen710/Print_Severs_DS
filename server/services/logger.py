"""结构化日志服务。

- 写入 logs/ 目录下按日期轮转的日志文件
- 维护内存环形缓冲区，用于 Web 展示。
"""

from __future__ import annotations

import logging
import os
from collections import deque
from datetime import datetime
from typing import Deque, List, Optional

from server.config import get_config

# ---------------------------------------------------------------------------
# 内存环形缓冲区（对于我们的用途来说已足够线程安全）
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
    """返回最近的日志条目（最新的在前）。"""
    items = list(_buffer)
    return items[-count:][::-1]


# ---------------------------------------------------------------------------
# 文件日志设置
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

    # 移除已有处理器，避免重载时重复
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
# 公开日志 API
# ---------------------------------------------------------------------------


def _log(level: str, message: str, ip: str = "-"):
    """核心日志函数 — 写入环形缓冲区和文件。"""
    _MAX_ENTRIES = get_config()["logging"].get("max_entries_memory", 500)
    if len(_buffer) >= _MAX_ENTRIES:
        # 带 maxlen 的 deque 会处理这个，但如果配置变了...
        pass

    entry = _make_entry(level, message, ip)
    _buffer.append(entry)

    # 同时写入文件
    try:
        fl = _get_file_logger()
        log_method = getattr(fl, level.lower(), fl.info)
        log_method(f"[{ip}] {message}")
    except Exception:
        pass  # 不要让日志失败导致应用崩溃


def info(message: str, ip: str = "-"):
    _log("INFO", message, ip)


def warning(message: str, ip: str = "-"):
    _log("WARNING", message, ip)


def error(message: str, ip: str = "-"):
    _log("ERROR", message, ip)


def debug(message: str, ip: str = "-"):
    _log("DEBUG", message, ip)


# 同时以类形式暴露，方便使用
class PrintLogger:
    """带 IP 地址的日志记录器，便于上下文日志记录。"""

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
