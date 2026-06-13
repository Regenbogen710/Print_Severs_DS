"""Printer service — status checking + GDI-based print execution.

Target: Lenovo LJ2205 (GDI / host-based monochrome laser printer).

Uses Windows GDI via pywin32 to render content for the printer driver.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from server.config import get_config
from server.services.logger import info as log_info
from server.services.logger import warning as log_warning
from server.services.logger import error as log_error

# ---------------------------------------------------------------------------
# Windows-specific imports (graceful fallback for non-Windows dev)
# ---------------------------------------------------------------------------

_WIN32_AVAILABLE = False
try:
    if sys.platform == "win32":
        import win32con
        import win32print
        import win32ui
        import win32gui

        _WIN32_AVAILABLE = True
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Printer status constants (from win32print / Windows SDK)
# ---------------------------------------------------------------------------

PRINTER_STATUS_OK = 0x00000000
PRINTER_STATUS_PAUSED = 0x00000001
PRINTER_STATUS_ERROR = 0x00000002
PRINTER_STATUS_PENDING_DELETION = 0x00000004
PRINTER_STATUS_PAPER_JAM = 0x00000008
PRINTER_STATUS_PAPER_OUT = 0x00000010
PRINTER_STATUS_MANUAL_FEED = 0x00000020
PRINTER_STATUS_PAPER_PROBLEM = 0x00000040
PRINTER_STATUS_OFFLINE = 0x00000080
PRINTER_STATUS_IO_ACTIVE = 0x00000100
PRINTER_STATUS_BUSY = 0x00000200
PRINTER_STATUS_PRINTING = 0x00000400
PRINTER_STATUS_OUTPUT_BIN_FULL = 0x00000800
PRINTER_STATUS_NOT_AVAILABLE = 0x00001000
PRINTER_STATUS_WAITING = 0x00002000
PRINTER_STATUS_PROCESSING = 0x00004000
PRINTER_STATUS_INITIALIZING = 0x00008000
PRINTER_STATUS_WARMING_UP = 0x00010000
PRINTER_STATUS_TONER_LOW = 0x00020000
PRINTER_STATUS_NO_TONER = 0x00040000
PRINTER_STATUS_PAGE_PUNT = 0x00080000
PRINTER_STATUS_USER_INTERVENTION = 0x00100000
PRINTER_STATUS_OUT_OF_MEMORY = 0x00200000
PRINTER_STATUS_DOOR_OPEN = 0x00400000
PRINTER_STATUS_SERVER_UNKNOWN = 0x00800000
PRINTER_STATUS_POWER_SAVE = 0x01000000

# Map status bits to human-readable descriptions
_STATUS_DESCRIPTIONS = {
    PRINTER_STATUS_PAUSED: "打印机已暂停",
    PRINTER_STATUS_ERROR: "打印机错误",
    PRINTER_STATUS_PENDING_DELETION: "打印机正在删除",
    PRINTER_STATUS_PAPER_JAM: "卡纸",
    PRINTER_STATUS_PAPER_OUT: "缺纸",
    PRINTER_STATUS_MANUAL_FEED: "需要手动送纸",
    PRINTER_STATUS_PAPER_PROBLEM: "纸张问题",
    PRINTER_STATUS_OFFLINE: "打印机离线",
    PRINTER_STATUS_IO_ACTIVE: "打印机忙",
    PRINTER_STATUS_BUSY: "打印机繁忙",
    PRINTER_STATUS_PRINTING: "正在打印",
    PRINTER_STATUS_OUTPUT_BIN_FULL: "出纸槽已满",
    PRINTER_STATUS_NOT_AVAILABLE: "打印机不可用",
    PRINTER_STATUS_WAITING: "等待中",
    PRINTER_STATUS_PROCESSING: "处理中",
    PRINTER_STATUS_INITIALIZING: "初始化中",
    PRINTER_STATUS_WARMING_UP: "预热中",
    PRINTER_STATUS_TONER_LOW: "碳粉不足",
    PRINTER_STATUS_NO_TONER: "碳粉耗尽",
    PRINTER_STATUS_PAGE_PUNT: "无法打印页面",
    PRINTER_STATUS_USER_INTERVENTION: "需要用户干预",
    PRINTER_STATUS_OUT_OF_MEMORY: "打印机内存不足",
    PRINTER_STATUS_DOOR_OPEN: "打印机舱门打开",
    PRINTER_STATUS_SERVER_UNKNOWN: "打印服务器未知",
    PRINTER_STATUS_POWER_SAVE: "节能模式",
}

# Status bits that indicate the printer is NOT ready
_ERROR_STATUS_BITS = (
    PRINTER_STATUS_ERROR
    | PRINTER_STATUS_PAPER_JAM
    | PRINTER_STATUS_PAPER_OUT
    | PRINTER_STATUS_PAPER_PROBLEM
    | PRINTER_STATUS_OFFLINE
    | PRINTER_STATUS_NOT_AVAILABLE
    | PRINTER_STATUS_NO_TONER
    | PRINTER_STATUS_USER_INTERVENTION
    | PRINTER_STATUS_DOOR_OPEN
    | PRINTER_STATUS_OUT_OF_MEMORY
)

# Status bits that are non-critical (printer can still print)
_WARNING_STATUS_BITS = (
    PRINTER_STATUS_TONER_LOW
    | PRINTER_STATUS_WARMING_UP
    | PRINTER_STATUS_INITIALIZING
    | PRINTER_STATUS_POWER_SAVE
    | PRINTER_STATUS_BUSY
    | PRINTER_STATUS_IO_ACTIVE
)


@dataclass
class PrinterStatus:
    """Structured printer status result."""

    online: bool
    ready: bool              # True if printer can accept jobs
    status_code: int         # Raw status bitmask
    status_text: str         # Overall status description
    details: List[str]       # Individual status flags decoded

    def to_dict(self) -> dict:
        return {
            "online": self.online,
            "ready": self.ready,
            "status_code": self.status_code,
            "status_text": self.status_text,
            "details": self.details,
        }


# ---------------------------------------------------------------------------
# Status checking
# ---------------------------------------------------------------------------


def check_printer_status(printer_name: str | None = None) -> PrinterStatus:
    """Check the current status of the Lenovo LJ2205 printer.

    Returns a PrinterStatus object describing the printer's state.
    """
    if printer_name is None:
        printer_name = get_config()["printer"]["name"]

    if not _WIN32_AVAILABLE:
        return PrinterStatus(
            online=False,
            ready=False,
            status_code=-1,
            status_text="Windows 打印服务不可用（非 Windows 系统或 pywin32 未安装）",
            details=["pywin32 / win32print not available"],
        )

    try:
        handle = win32print.OpenPrinter(printer_name)
        try:
            info = win32print.GetPrinter(handle, 2)
            status_code = info.get("Status", 0)
            # cJobs = info.get("cJobs", 0)  # number of jobs queued
        finally:
            win32print.ClosePrinter(handle)
    except Exception as exc:
        msg = str(exc)
        return PrinterStatus(
            online=False,
            ready=False,
            status_code=-1,
            status_text=f"无法连接打印机: {msg}",
            details=[msg],
        )

    # Decode status bits
    details: List[str] = []
    has_error = False
    has_warning = False

    if status_code == 0:
        details.append("就绪")

    for bit, desc in _STATUS_DESCRIPTIONS.items():
        if status_code & bit:
            details.append(desc)
            if bit & _ERROR_STATUS_BITS:
                has_error = True
            elif bit & _WARNING_STATUS_BITS:
                has_warning = True

    # Determine overall state
    online = not (status_code & PRINTER_STATUS_OFFLINE) and not (
        status_code & PRINTER_STATUS_NOT_AVAILABLE
    )
    ready = not has_error and status_code != -1

    # Build summary text
    if status_code == 0:
        status_text = "就绪"
    elif has_error:
        error_details = [d for d in details if d != "就绪"]
        status_text = f"错误: {'; '.join(error_details)}"
    elif has_warning:
        status_text = f"警告: {'; '.join(details)}"
    else:
        status_text = "状态未知"

    return PrinterStatus(
        online=online,
        ready=ready,
        status_code=status_code,
        status_text=status_text,
        details=details,
    )


# ---------------------------------------------------------------------------
# GDI Print execution
# ---------------------------------------------------------------------------

# Device capability constants (from wingdi.h)
HORZRES = 8          # Printable width in device units
VERTRES = 10         # Printable height in device units
LOGPIXELSX = 88      # DPI in X direction
LOGPIXELSY = 90      # DPI in Y direction
PHYSICALWIDTH = 110  # Physical page width
PHYSICALHEIGHT = 111 # Physical page height
PHYSICALOFFSETX = 112  # Left margin
PHYSICALOFFSETY = 113  # Top margin


def print_file(
    file_path: str,
    file_type: str,
    printer_name: str | None = None,
    copies: int = 1,
) -> Tuple[bool, str]:
    """Print a file to the Lenovo LJ2205 printer.

    Args:
        file_path: Path to the file to print.
        file_type: File type category ("pdf", "image", "text", "docx").
        printer_name: Printer name (uses config default if None).
        copies: Number of copies.

    Returns:
        (success, error_message) tuple.
    """
    if printer_name is None:
        printer_name = get_config()["printer"]["name"]

    if not _WIN32_AVAILABLE:
        return False, "Windows 打印服务不可用"

    if not os.path.exists(file_path):
        return False, f"文件不存在: {file_path}"

    handlers = {
        "pdf": _print_pdf,
        "image": _print_image,
        "text": _print_text,
        "docx": _print_docx,
        "doc": _print_docx,
        "rtf": _print_text,
        "html": _print_text,
    }

    handler = handlers.get(file_type)
    if handler is None:
        return False, f"不支持的文件类型: {file_type}"

    try:
        for copy_num in range(copies):
            ok, err = handler(file_path, printer_name)
            if not ok:
                return False, err
        return True, ""
    except Exception as exc:
        log_error(f"打印异常 [{file_type}]: {exc}")
        return False, str(exc)


# ---------------------------------------------------------------------------
# Image printing
# ---------------------------------------------------------------------------


def _print_image(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """Print an image file via GDI."""
    try:
        from PIL import Image, ImageWin
    except ImportError:
        return False, "Pillow 库未安装"

    try:
        img = Image.open(file_path)
    except Exception as exc:
        return False, f"无法打开图片: {exc}"

    # Convert to RGB if necessary (handles RGBA, P, CMYK, etc.)
    if img.mode not in ("RGB", "L", "1"):
        img = img.convert("RGB")

    # For a monochrome printer, convert to grayscale for predictable output
    cfg = get_config()
    dpi_target = cfg["printer"].get("dpi", 600)

    try:
        hdc = win32ui.CreateDC()
        hdc.CreatePrinterDC(printer_name)

        # Get printer capabilities
        printer_dpi_x = hdc.GetDeviceCaps(LOGPIXELSX)
        printer_dpi_y = hdc.GetDeviceCaps(LOGPIXELSY)
        printable_w = hdc.GetDeviceCaps(HORZRES)
        printable_h = hdc.GetDeviceCaps(VERTRES)
        offset_x = hdc.GetDeviceCaps(PHYSICALOFFSETX)
        offset_y = hdc.GetDeviceCaps(PHYSICALOFFSETY)

        # Calculate image dimensions at printer resolution
        img_w_inches = img.width / dpi_target if hasattr(img, "info") and "dpi" in img.info else img.width / 200
        img_h_inches = img.height / dpi_target if hasattr(img, "info") and "dpi" in img.info else img.height / 200

        # Try to get image DPI from EXIF
        img_dpi = img.info.get("dpi", None)
        if img_dpi and isinstance(img_dpi, tuple) and len(img_dpi) >= 2:
            img_w_inches = img.width / img_dpi[0]
            img_h_inches = img.height / img_dpi[1]

        # Convert inches to device units
        img_w_dev = int(img_w_inches * printer_dpi_x)
        img_h_dev = int(img_h_inches * printer_dpi_y)

        # Calculate available printable area in inches
        printable_w_inches = printable_w / printer_dpi_x
        printable_h_inches = printable_h / printer_dpi_y

        # Scale to fit within printable area
        scale_w = printable_w / img_w_dev if img_w_dev > 0 else 1
        scale_h = printable_h / img_h_dev if img_h_dev > 0 else 1
        scale = min(scale_w, scale_h, 1.0)  # Don't upscale

        print_w = int(img_w_dev * scale)
        print_h = int(img_h_dev * scale)

        # Center on page
        x = offset_x + (printable_w - print_w) // 2
        y = offset_y + (printable_h - print_h) // 2

        # If image needs to be resized for printing
        if scale < 1.0:
            new_w = int(img.width * scale)
            new_h = int(img.height * scale)
            if new_w > 0 and new_h > 0:
                img = img.resize((new_w, new_h), Image.LANCZOS)

        # Start the print job
        hdc.StartDoc("PrintServer - Image")
        hdc.StartPage()

        # Draw image onto printer DC
        dib = ImageWin.Dib(img)
        dib.draw(hdc.GetHandleOutput(), (x, y, x + print_w, y + print_h))

        hdc.EndPage()
        hdc.EndDoc()
        hdc.DeleteDC()

        log_info(f"图片打印成功: {os.path.basename(file_path)} ({img.width}x{img.height})")
        return True, ""

    except Exception as exc:
        try:
            hdc.DeleteDC()
        except Exception:
            pass
        return False, f"打印图片失败: {exc}"


# ---------------------------------------------------------------------------
# PDF printing (via PyMuPDF → image per page)
# ---------------------------------------------------------------------------


def _print_pdf(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """Print a PDF by rendering each page to an image, then printing via GDI."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return False, "PyMuPDF (fitz) 库未安装"

    try:
        doc = fitz.open(file_path)
    except Exception as exc:
        return False, f"无法打开 PDF: {exc}"

    cfg = get_config()
    dpi_target = cfg["printer"].get("dpi", 300)

    total_pages = len(doc)
    log_info(f"开始打印 PDF: {os.path.basename(file_path)} ({total_pages} 页)")

    for page_num in range(total_pages):
        try:
            page = doc[page_num]

            # Render page to a pixmap (image) at target DPI
            # zoom factor: target_dpi / 72 (PDF default DPI is 72)
            zoom = dpi_target / 72.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat)

            # Convert to PIL Image
            from PIL import Image

            if pix.n >= 4:  # CMYK or RGBA
                img = Image.frombytes("RGBA", [pix.width, pix.height], pix.samples)
                img = img.convert("L")  # Convert to grayscale for monochrome printer
            elif pix.n == 3:  # RGB
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                img = img.convert("L")
            else:  # Grayscale
                img = Image.frombytes("L", [pix.width, pix.height], pix.samples)

            # Save to temp file for printing
            import tempfile

            tmp_path = os.path.join(
                tempfile.gettempdir(), f"_printserver_page_{page_num:04d}.png"
            )
            img.save(tmp_path, "PNG")

            try:
                ok, err = _print_image(tmp_path, printer_name)
                if not ok:
                    doc.close()
                    return False, f"PDF 第 {page_num + 1} 页打印失败: {err}"
            finally:
                # Clean up temp file
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

            log_info(f"  PDF 第 {page_num + 1}/{total_pages} 页已发送")

        except Exception as exc:
            doc.close()
            return False, f"PDF 第 {page_num + 1} 页处理失败: {exc}"

    doc.close()
    log_info(f"PDF 打印完成: {os.path.basename(file_path)} ({total_pages} 页)")
    return True, ""


# ---------------------------------------------------------------------------
# Text file printing
# ---------------------------------------------------------------------------


def _print_text(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """Print a plain text file using GDI TextOut.

    Handles pagination, wrapping, and CJK text.
    """
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except Exception as exc:
        return False, f"无法读取文本文件: {exc}"

    if not text.strip():
        return False, "文件内容为空，跳过打印"

    try:
        hdc = win32ui.CreateDC()
        hdc.CreatePrinterDC(printer_name)

        # Get printer metrics
        printable_w = hdc.GetDeviceCaps(HORZRES)
        printable_h = hdc.GetDeviceCaps(VERTRES)
        offset_x = hdc.GetDeviceCaps(PHYSICALOFFSETX)
        offset_y = hdc.GetDeviceCaps(PHYSICALOFFSETY)
        dpi_y = hdc.GetDeviceCaps(LOGPIXELSY)

        # Select a monospace font that supports CJK
        # 10 point at printer DPI
        font_size = 10
        font_height = -int(font_size * dpi_y / 72)

        font = win32ui.CreateFont({
            "name": "Consolas",
            "height": font_height,
            "weight": 400,
        })
        old_font = hdc.SelectObject(font)

        # Calculate chars per line and lines per page
        # Get average char width for the selected font
        # For Consolas at 10pt on 600 DPI printer
        char_width = int(font_size * dpi_y / 72 * 0.6)  # Approximate
        line_height = int(font_size * dpi_y / 72 * 1.2)

        chars_per_line = max(1, (printable_w - offset_x * 2) // char_width)
        lines_per_page = max(1, (printable_h - offset_y * 2) // line_height)

        # Split text into lines (handle both \n and long lines)
        raw_lines = text.splitlines()

        # Word-wrap each line
        wrapped_lines = []
        for line in raw_lines:
            if line == "":
                wrapped_lines.append("")
                continue
            while len(line) > chars_per_line:
                # Try to break at a space
                break_at = chars_per_line
                space_idx = line.rfind(" ", 0, chars_per_line)
                if space_idx > chars_per_line // 2:
                    break_at = space_idx + 1
                wrapped_lines.append(line[:break_at])
                line = line[break_at:].lstrip()
            if line:
                wrapped_lines.append(line)

        total_pages = (len(wrapped_lines) + lines_per_page - 1) // lines_per_page

        hdc.StartDoc("PrintServer - Text")
        for page_num in range(total_pages):
            hdc.StartPage()

            start_line = page_num * lines_per_page
            for i in range(lines_per_page):
                idx = start_line + i
                if idx >= len(wrapped_lines):
                    break
                line_text = wrapped_lines[idx]
                y = offset_y + i * line_height
                hdc.TextOut(offset_x, y, line_text)

            hdc.EndPage()

        hdc.EndDoc()
        hdc.SelectObject(old_font)
        hdc.DeleteDC()

        log_info(f"文本打印成功: {os.path.basename(file_path)} ({total_pages} 页)")
        return True, ""

    except Exception as exc:
        try:
            hdc.DeleteDC()
        except Exception:
            pass
        return False, f"打印文本失败: {exc}"


# ---------------------------------------------------------------------------
# Word document printing
# ---------------------------------------------------------------------------


def _print_docx(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """Print a Word document.

    If config 'office.use_com_print' is True and Word is available,
    uses COM automation. Otherwise, extracts and prints text content.
    """
    cfg = get_config()
    use_com = cfg.get("office", {}).get("use_com_print", False)

    if use_com and sys.platform == "win32":
        return _print_docx_via_com(file_path, printer_name)
    else:
        return _print_docx_via_text(file_path, printer_name)


def _print_docx_via_com(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """Print .docx using Microsoft Word COM automation."""
    try:
        import win32com.client
    except ImportError:
        return False, "win32com 未安装，无法使用 COM 打印"

    word = None
    doc = None
    try:
        word = win32com.client.Dispatch("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0

        doc = word.Documents.Open(os.path.abspath(file_path))

        # Set active printer
        word.ActivePrinter = printer_name

        # Print (background=False waits for completion)
        doc.PrintOut(Background=False)

        log_info(f"Word 文档打印成功 (COM): {os.path.basename(file_path)}")
        return True, ""

    except Exception as exc:
        return False, f"COM 打印 Word 失败: {exc}"
    finally:
        if doc is not None:
            try:
                doc.Close(SaveChanges=0)
            except Exception:
                pass
        if word is not None:
            try:
                word.Quit()
            except Exception:
                pass


def _print_docx_via_text(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """Print .docx by extracting text content, then printing as text."""
    try:
        from docx import Document
    except ImportError:
        return False, "python-docx 库未安装"

    try:
        doc = Document(file_path)

        # Extract text from paragraphs
        lines = []
        for para in doc.paragraphs:
            text = para.text
            if text.strip():
                lines.append(text)
            else:
                lines.append("")

        # Also include table content
        for table in doc.tables:
            lines.append("")  # separator
            for row in table.rows:
                row_text = "  |  ".join(
                    cell.text.strip() for cell in row.cells
                )
                lines.append(row_text)

        full_text = "\n".join(lines)

        # Write to temp text file and print via text handler
        import tempfile

        tmp_path = os.path.join(
            tempfile.gettempdir(), "_printserver_docx.txt"
        )
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(full_text)

        try:
            ok, err = _print_text(tmp_path, printer_name)
            if ok:
                log_info(
                    f"Word 文档打印成功 (文本模式): {os.path.basename(file_path)}"
                )
            return ok, err
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass

    except Exception as exc:
        return False, f"处理 Word 文档失败: {exc}"
