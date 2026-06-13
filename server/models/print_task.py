"""打印任务数据模型。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class TaskStatus(str, Enum):
    """打印任务生命周期状态。"""

    PENDING = "pending"           # 已排队，等待打印
    PRINTING = "printing"         # 正在发送到打印机
    COMPLETED = "completed"       # 已成功打印
    FAILED = "failed"             # 打印失败，出错
    CANCELLED = "cancelled"       # 管理员在打印前取消


@dataclass
class PrintTask:
    """表示打印队列中的单个打印作业。"""

    # ---- 不可变标识 ----
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    original_filename: str = ""
    file_type: str = ""           # 文件类型，如 "pdf"、"png"、"docx"、"txt"
    file_size: int = 0            # 文件大小（字节）
    upload_time: datetime = field(default_factory=datetime.now)

    # ---- 可变状态 ----
    status: TaskStatus = TaskStatus.PENDING
    error_message: str = ""
    pages: int = 0                # 页数（分析后填充）
    stored_path: str = ""         # uploads/ 目录下的临时文件路径

    # ---- 打印元数据 ----
    copies: int = 1
    uploaded_by: str = ""         # 上传者用户名

    def to_dict(self) -> dict:
        """序列化为 JSON 兼容字典。"""
        return {
            "id": self.id,
            "original_filename": self.original_filename,
            "file_type": self.file_type,
            "file_size": self.file_size,
            "file_size_mb": round(self.file_size / (1024 * 1024), 2),
            "upload_time": self.upload_time.isoformat(),
            "status": self.status.value,
            "error_message": self.error_message,
            "pages": self.pages,
            "copies": self.copies,
            "uploaded_by": self.uploaded_by,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PrintTask":
        """从字典反序列化（用于队列状态恢复）。"""
        task = cls(
            id=d["id"],
            original_filename=d.get("original_filename", ""),
            file_type=d.get("file_type", ""),
            file_size=d.get("file_size", 0),
            upload_time=datetime.fromisoformat(d["upload_time"])
            if d.get("upload_time")
            else datetime.now(),
            copies=d.get("copies", 1),
            uploaded_by=d.get("uploaded_by", ""),
        )
        task.status = TaskStatus(d.get("status", "pending"))
        task.error_message = d.get("error_message", "")
        task.pages = d.get("pages", 0)
        task.stored_path = d.get("stored_path", "")
        return task
