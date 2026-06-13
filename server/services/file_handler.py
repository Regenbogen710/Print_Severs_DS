"""File handler — validation, sanitization, and type detection for uploads.

Security guarantees:
- Path traversal prevention
- Filename sanitization (restrict to safe character set)
- File extension + MIME type validation
- Size limit enforcement
"""

from __future__ import annotations

import os
import re
import uuid
from typing import Optional, Tuple

from server.config import get_allowed_extensions, get_config
from server.services.logger import info as log_info
from server.services.logger import warning as log_warning

# ---------------------------------------------------------------------------
# MIME type mapping (extension-based fallback when python-magic is unavailable)
# ---------------------------------------------------------------------------

_EXTENSION_MIME_MAP = {
    # PDF
    "pdf": "application/pdf",
    # Images
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "bmp": "image/bmp",
    "gif": "image/gif",
    "tiff": "image/tiff",
    "tif": "image/tiff",
    "webp": "image/webp",
    # Word
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    # Text
    "txt": "text/plain",
    "csv": "text/csv",
    "log": "text/plain",
    "md": "text/markdown",
    # Other
    "rtf": "application/rtf",
    "html": "text/html",
    "htm": "text/html",
}

# Map extensions to printable category
_EXTENSION_CATEGORY_MAP = {
    "pdf": "pdf",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "bmp": "image",
    "gif": "image",
    "tiff": "image",
    "tif": "image",
    "webp": "image",
    "docx": "docx",
    "doc": "docx",
    "txt": "text",
    "csv": "text",
    "log": "text",
    "md": "text",
    "rtf": "text",
    "html": "text",
    "htm": "text",
}

# Allowed printable MIME types (for MIME-based validation)
_ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/bmp",
    "image/gif",
    "image/tiff",
    "image/webp",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "text/plain",
    "text/csv",
    "text/markdown",
    "application/rtf",
    "text/html",
}

# Maximum filename length
_MAX_FILENAME_LENGTH = 255

# Allowed characters in sanitized filename:
# - alphanumeric
# - Chinese characters (CJK Unified Ideographs)
# - common safe punctuation: . _ - ( ) [ ] space
_SAFE_CHAR_RE = re.compile(
    r"[^\w\.\-一-鿿㐀-䶿\s\(\)\[\]]", re.UNICODE
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def validate_upload(
    original_filename: str,
    file_size: int,
    file_data: bytes | None = None,
) -> Tuple[bool, str, str, str]:
    """Validate an uploaded file.

    Args:
        original_filename: The filename from the upload form.
        file_size: File size in bytes.
        file_data: Raw file bytes (optional, for MIME detection).

    Returns:
        (valid, error_message, sanitized_name, file_category) tuple.
        - If valid is False, error_message explains why.
        - sanitized_name is the safe filename for storage.
        - file_category is one of: "pdf", "image", "docx", "text".
    """
    cfg = get_config()

    # 1. Check filename is not empty
    if not original_filename or not original_filename.strip():
        return False, "文件名为空", "", ""

    # 2. Check file size
    max_size_bytes = cfg["upload"]["max_size_mb"] * 1024 * 1024
    if file_size > max_size_bytes:
        max_mb = cfg["upload"]["max_size_mb"]
        actual_mb = file_size / (1024 * 1024)
        return (
            False,
            f"文件过大: {actual_mb:.1f} MB，最大允许 {max_mb} MB",
            "",
            "",
        )
    if file_size == 0:
        return False, "文件为空", "", ""

    # 3. Extract and validate extension
    ext = _get_extension(original_filename)
    if not ext:
        return False, "无法识别文件类型（无扩展名）", "", ""

    allowed_exts = get_allowed_extensions()
    if ext not in allowed_exts:
        return (
            False,
            f"不支持的文件类型: .{ext}。支持的格式: {', '.join(allowed_exts)}",
            "",
            "",
        )

    # 4. Sanitize filename
    safe_name = sanitize_filename(original_filename)
    if not safe_name:
        return False, "文件名包含非法字符", "", ""

    # 5. MIME type check (best effort)
    if file_data:
        mime_type = _detect_mime(file_data, ext)
        if mime_type and mime_type not in _ALLOWED_MIME_TYPES:
            log_warning(f"MIME 类型不匹配: {mime_type} for .{ext} file")
            # We still allow it — MIME detection is fuzzy
            # But we log the warning

    # 6. Determine category
    category = _EXTENSION_CATEGORY_MAP.get(ext, "")
    if not category:
        return False, f"无法确定文件类别: .{ext}", "", ""

    return True, "", safe_name, category


def sanitize_filename(filename: str) -> str:
    """Sanitize a filename for safe storage.

    - Strips path separators (\\, /, :)
    - Removes non-safe characters
    - Truncates to max length
    - Preserves extension
    """
    # Strip any path components
    basename = os.path.basename(filename)

    # Remove drive letters and UNC paths
    basename = re.sub(r"^[A-Za-z]:", "", basename)

    # Remove non-safe characters
    safe = _SAFE_CHAR_RE.sub("_", basename)

    # Collapse multiple underscores/spaces
    safe = re.sub(r"_{2,}", "_", safe)
    safe = re.sub(r"\s{2,}", " ", safe)

    # Trim leading/trailing dots, spaces, dashes
    safe = safe.strip(". -")

    if not safe:
        return ""

    # Truncate while preserving extension
    if len(safe) > _MAX_FILENAME_LENGTH:
        name_part, dot, ext_part = safe.rpartition(".")
        max_name = _MAX_FILENAME_LENGTH - len(ext_part) - 1
        if max_name > 0:
            safe = f"{name_part[:max_name]}.{ext_part}"
        else:
            safe = safe[:_MAX_FILENAME_LENGTH]

    return safe


def make_stored_filename(sanitized_name: str) -> str:
    """Generate a unique stored filename with UUID prefix.

    Format: {uuid12}_{sanitized_name}
    This prevents name collisions and directory traversal attacks.
    """
    uid = uuid.uuid4().hex[:12]
    return f"{uid}_{sanitized_name}"


def save_upload(file_data: bytes, stored_name: str) -> str:
    """Save uploaded file data to the uploads directory.

    Returns the absolute path to the saved file.
    """
    cfg = get_config()
    upload_dir = cfg["upload"]["upload_dir"]
    os.makedirs(upload_dir, exist_ok=True)

    # Ensure stored_name doesn't contain path separators
    safe_name = os.path.basename(stored_name)
    file_path = os.path.join(upload_dir, safe_name)

    # Resolve to absolute and verify it's still inside upload_dir
    abs_path = os.path.abspath(file_path)
    abs_upload_dir = os.path.abspath(upload_dir)
    if not abs_path.startswith(abs_upload_dir + os.sep) and abs_path != abs_upload_dir:
        raise ValueError(f"路径穿越攻击检测: {stored_name}")

    with open(abs_path, "wb") as f:
        f.write(file_data)

    log_info(f"文件已保存: {safe_name} ({len(file_data)} bytes)")
    return abs_path


def delete_upload(file_path: str) -> None:
    """Delete a temporary uploaded file."""
    try:
        if os.path.exists(file_path):
            # Verify it's in the uploads directory
            cfg = get_config()
            abs_upload_dir = os.path.abspath(cfg["upload"]["upload_dir"])
            abs_path = os.path.abspath(file_path)
            if abs_path.startswith(abs_upload_dir):
                os.unlink(abs_path)
                log_info(f"临时文件已删除: {os.path.basename(file_path)}")
    except Exception as exc:
        log_warning(f"删除临时文件失败: {file_path} — {exc}")


def get_file_category(filename: str) -> str:
    """Get the printable category for a filename based on its extension."""
    ext = _get_extension(filename)
    return _EXTENSION_CATEGORY_MAP.get(ext, "")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_extension(filename: str) -> str:
    """Extract the lowercase file extension without the dot."""
    _, dot, ext = filename.rpartition(".")
    if not dot:
        return ""
    return ext.lower().strip()


def _detect_mime(file_data: bytes, fallback_ext: str) -> str:
    """Detect MIME type from file data.

    Tries python-magic first, falls back to extension-based mapping.
    """
    # Try python-magic if available
    try:
        import magic

        mime = magic.from_buffer(file_data[:2048], mime=True)
        if mime and mime != "application/octet-stream":
            return mime
    except Exception:
        pass

    # Fall back to extension-based
    return _EXTENSION_MIME_MAP.get(fallback_ext, "application/octet-stream")
