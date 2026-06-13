"""Print task data model."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class TaskStatus(str, Enum):
    """Print task lifecycle states."""

    PENDING = "pending"           # Queued, waiting to print
    PRINTING = "printing"         # Currently being sent to printer
    COMPLETED = "completed"       # Successfully printed
    FAILED = "failed"             # Print failed with error
    CANCELLED = "cancelled"       # Cancelled by admin before printing


@dataclass
class PrintTask:
    """Represents a single print job in the queue."""

    # ---- immutable identity ----
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    original_filename: str = ""
    file_type: str = ""           # e.g. "pdf", "png", "docx", "txt"
    file_size: int = 0            # bytes
    upload_time: datetime = field(default_factory=datetime.now)

    # ---- mutable state ----
    status: TaskStatus = TaskStatus.PENDING
    error_message: str = ""
    pages: int = 0                # Number of pages (filled after analysis)
    stored_path: str = ""         # Path to temp file in uploads/

    # ---- print metadata ----
    copies: int = 1
    uploaded_by: str = ""         # Username who uploaded

    def to_dict(self) -> dict:
        """Serialize to JSON-compatible dict."""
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
        """Deserialize from dict (used for queue state restore)."""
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
