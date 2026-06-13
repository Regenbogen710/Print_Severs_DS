"""文件处理器 — 上传文件的验证、清理和类型检测。

安全性保障：
- 路径穿越防护
- 文件名清理（限制为安全字符集）
- 文件扩展名 + MIME 类型验证
- 大小限制强制执行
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
# MIME 类型映射（当 python-magic 不可用时，基于扩展名的回退方案）
# ---------------------------------------------------------------------------

_EXTENSION_MIME_MAP = {
    # PDF 格式
    "pdf": "application/pdf",
    # 图片
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "bmp": "image/bmp",
    "gif": "image/gif",
    "tiff": "image/tiff",
    "tif": "image/tiff",
    "webp": "image/webp",
    # Word 文档
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    # 文本
    "txt": "text/plain",
    "csv": "text/csv",
    "log": "text/plain",
    "md": "text/markdown",
    # 其他
    "rtf": "application/rtf",
    "html": "text/html",
    "htm": "text/html",
}

# 将扩展名映射为可打印类别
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

# 允许的可打印 MIME 类型（用于基于 MIME 的验证）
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

# 最大文件名长度
_MAX_FILENAME_LENGTH = 255

# 清理后文件名中允许的字符：
# - 字母数字
# - 中文字符（中日韩统一表意文字）
# - 常见安全标点符号: . _ - ( ) [ ] 空格
_SAFE_CHAR_RE = re.compile(
    r"[^\w\.\-一-鿿㐀-䶿\s\(\)\[\]]", re.UNICODE
)


# ---------------------------------------------------------------------------
# 公共 API
# ---------------------------------------------------------------------------


def validate_upload(
    original_filename: str,
    file_size: int,
    file_data: bytes | None = None,
) -> Tuple[bool, str, str, str]:
    """验证上传的文件。

    参数:
        original_filename: 来自上传表单的文件名。
        file_size: 文件大小（字节）。
        file_data: 原始文件字节（可选，用于 MIME 检测）。

    返回:
        (valid, error_message, sanitized_name, file_category) 元组。
        - 如果 valid 为 False，error_message 说明原因。
        - sanitized_name 是用于存储的安全文件名。
        - file_category 取值如下: "pdf"、"image"、"docx"、"text"。
    """
    cfg = get_config()

    # 1. 检查文件名是否为空
    if not original_filename or not original_filename.strip():
        return False, "文件名为空", "", ""

    # 2. 检查文件大小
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

    # 3. 提取并验证扩展名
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

    # 4. 清理文件名
    safe_name = sanitize_filename(original_filename)
    if not safe_name:
        return False, "文件名包含非法字符", "", ""

    # 5. MIME 类型检查（尽力而为）
    if file_data:
        mime_type = _detect_mime(file_data, ext)
        if mime_type and mime_type not in _ALLOWED_MIME_TYPES:
            log_warning(f"MIME 类型不匹配: {mime_type} for .{ext} file")
            # 仍然允许通过 — MIME 检测是模糊的
            # 但我们记录警告

    # 6. 确定类别
    category = _EXTENSION_CATEGORY_MAP.get(ext, "")
    if not category:
        return False, f"无法确定文件类别: .{ext}", "", ""

    return True, "", safe_name, category


def sanitize_filename(filename: str) -> str:
    """清理文件名以确保安全存储。

    - 剥离路径分隔符（\\、/、:）
    - 移除非安全字符
    - 截断至最大长度
    - 保留扩展名
    """
    # 剥离所有路径组件
    basename = os.path.basename(filename)

    # 移除驱动器号和 UNC 路径
    basename = re.sub(r"^[A-Za-z]:", "", basename)

    # 移除非安全字符
    safe = _SAFE_CHAR_RE.sub("_", basename)

    # 合并多个连续的下划线/空格
    safe = re.sub(r"_{2,}", "_", safe)
    safe = re.sub(r"\s{2,}", " ", safe)

    # 修剪首尾的点号、空格、短横线
    safe = safe.strip(". -")

    if not safe:
        return ""

    # 截断同时保留扩展名
    if len(safe) > _MAX_FILENAME_LENGTH:
        name_part, dot, ext_part = safe.rpartition(".")
        max_name = _MAX_FILENAME_LENGTH - len(ext_part) - 1
        if max_name > 0:
            safe = f"{name_part[:max_name]}.{ext_part}"
        else:
            safe = safe[:_MAX_FILENAME_LENGTH]

    return safe


def make_stored_filename(sanitized_name: str) -> str:
    """生成带有 UUID 前缀的唯一存储文件名。

    格式: {uuid12}_{sanitized_name}
    这可以防止文件名冲突和目录穿越攻击。
    """
    uid = uuid.uuid4().hex[:12]
    return f"{uid}_{sanitized_name}"


def save_upload(file_data: bytes, stored_name: str) -> str:
    """将上传的文件数据保存到上传目录。

    返回保存后文件的绝对路径。
    """
    cfg = get_config()
    upload_dir = cfg["upload"]["upload_dir"]
    os.makedirs(upload_dir, exist_ok=True)

    # 确保 stored_name 不包含路径分隔符
    safe_name = os.path.basename(stored_name)
    file_path = os.path.join(upload_dir, safe_name)

    # 解析为绝对路径，并验证它仍在 upload_dir 内
    abs_path = os.path.abspath(file_path)
    abs_upload_dir = os.path.abspath(upload_dir)
    if not abs_path.startswith(abs_upload_dir + os.sep) and abs_path != abs_upload_dir:
        raise ValueError(f"路径穿越攻击检测: {stored_name}")

    with open(abs_path, "wb") as f:
        f.write(file_data)

    log_info(f"文件已保存: {safe_name} ({len(file_data)} bytes)")
    return abs_path


def delete_upload(file_path: str) -> None:
    """删除临时上传的文件。"""
    try:
        if os.path.exists(file_path):
            # 验证文件是否在上传目录中
            cfg = get_config()
            abs_upload_dir = os.path.abspath(cfg["upload"]["upload_dir"])
            abs_path = os.path.abspath(file_path)
            if abs_path.startswith(abs_upload_dir):
                os.unlink(abs_path)
                log_info(f"临时文件已删除: {os.path.basename(file_path)}")
    except Exception as exc:
        log_warning(f"删除临时文件失败: {file_path} — {exc}")


def get_file_category(filename: str) -> str:
    """根据扩展名获取文件的可打印类别。"""
    ext = _get_extension(filename)
    return _EXTENSION_CATEGORY_MAP.get(ext, "")


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------


def _get_extension(filename: str) -> str:
    """提取不带点号的小写文件扩展名。"""
    _, dot, ext = filename.rpartition(".")
    if not dot:
        return ""
    return ext.lower().strip()


def _detect_mime(file_data: bytes, fallback_ext: str) -> str:
    """从文件数据中检测 MIME 类型。

    首先尝试 python-magic，失败则回退到基于扩展名的映射。
    """
    # 如果可用，先尝试 python-magic
    try:
        import magic

        mime = magic.from_buffer(file_data[:2048], mime=True)
        if mime and mime != "application/octet-stream":
            return mime
    except Exception:
        pass

    # 回退到基于扩展名的映射
    return _EXTENSION_MIME_MAP.get(fallback_ext, "application/octet-stream")
