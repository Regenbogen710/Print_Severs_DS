"""打印机服务 — 状态检查 + 基于 GDI 的打印执行。

目标打印机: Lenovo LJ2205（GDI/主机端单色激光打印机）。

使用 Windows GDI（通过 pywin32）为打印机驱动渲染打印内容。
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
# Windows 专用导入（非 Windows 开发环境优雅降级）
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
# 打印机状态常量（来自 win32print / Windows SDK）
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

# 将状态位映射为人类可读的描述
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

# 表示打印机未就绪的状态位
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

# 非关键状态位（打印机仍可继续打印）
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
    """结构化的打印机状态结果。"""

    online: bool
    ready: bool              # 打印机是否可以接受打印任务时为 True
    status_code: int         # 原始状态位掩码
    status_text: str         # 整体状态描述
    details: List[str]       # 已解码的各个状态标志

    def to_dict(self) -> dict:
        return {
            "online": self.online,
            "ready": self.ready,
            "status_code": self.status_code,
            "status_text": self.status_text,
            "details": self.details,
        }


# ---------------------------------------------------------------------------
# 状态检查
# ---------------------------------------------------------------------------


def check_printer_status(printer_name: str | None = None) -> PrinterStatus:
    """检查 Lenovo LJ2205 打印机的当前状态。

    返回一个 PrinterStatus 对象，描述打印机的状态。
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
            # cJobs = info.get("cJobs", 0)  # 队列中的打印任务数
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

    # 解码状态位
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

    # 判断整体状态
    online = not (status_code & PRINTER_STATUS_OFFLINE) and not (
        status_code & PRINTER_STATUS_NOT_AVAILABLE
    )
    ready = not has_error and status_code != -1

    # 构建摘要文本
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
# GDI 打印执行
# ---------------------------------------------------------------------------

# 设备能力常量（来自 wingdi.h）
HORZRES = 8          # 可打印宽度（设备单位）
VERTRES = 10         # 可打印高度（设备单位）
LOGPIXELSX = 88      # X 方向 DPI
LOGPIXELSY = 90      # Y 方向 DPI
PHYSICALWIDTH = 110  # 物理页面宽度
PHYSICALHEIGHT = 111 # 物理页面高度
PHYSICALOFFSETX = 112  # 左边距
PHYSICALOFFSETY = 113  # 上边距


def print_file(
    file_path: str,
    file_type: str,
    printer_name: str | None = None,
    copies: int = 1,
) -> Tuple[bool, str]:
    """将文件打印到 Lenovo LJ2205 打印机。

    参数:
        file_path: 要打印的文件路径。
        file_type: 文件类型分类（"pdf"、"image"、"text"、"docx"）。
        printer_name: 打印机名称（为 None 时使用 config 默认值）。
        copies: 打印份数。

    返回:
        (success, error_message) 元组。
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
# 图片打印
# ---------------------------------------------------------------------------


def _print_image(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """通过 GDI 打印图片文件。"""
    try:
        from PIL import Image, ImageWin
    except ImportError:
        return False, "Pillow 库未安装"

    try:
        img = Image.open(file_path)
    except Exception as exc:
        return False, f"无法打开图片: {exc}"

    # 如有必要，转换为 RGB（处理 RGBA、P、CMYK 等模式）
    if img.mode not in ("RGB", "L", "1"):
        img = img.convert("RGB")

    # 对于单色打印机，转换为灰度以获得可预测的输出
    cfg = get_config()
    dpi_target = cfg["printer"].get("dpi", 600)

    try:
        hdc = win32ui.CreateDC()
        hdc.CreatePrinterDC(printer_name)

        # 获取打印机能力参数
        printer_dpi_x = hdc.GetDeviceCaps(LOGPIXELSX)
        printer_dpi_y = hdc.GetDeviceCaps(LOGPIXELSY)
        printable_w = hdc.GetDeviceCaps(HORZRES)
        printable_h = hdc.GetDeviceCaps(VERTRES)
        offset_x = hdc.GetDeviceCaps(PHYSICALOFFSETX)
        offset_y = hdc.GetDeviceCaps(PHYSICALOFFSETY)

        # 按打印机分辨率计算图片尺寸
        img_w_inches = img.width / dpi_target if hasattr(img, "info") and "dpi" in img.info else img.width / 200
        img_h_inches = img.height / dpi_target if hasattr(img, "info") and "dpi" in img.info else img.height / 200

        # 尝试从 EXIF 获取图片 DPI
        img_dpi = img.info.get("dpi", None)
        if img_dpi and isinstance(img_dpi, tuple) and len(img_dpi) >= 2:
            img_w_inches = img.width / img_dpi[0]
            img_h_inches = img.height / img_dpi[1]

        # 将英寸转换为设备单位
        img_w_dev = int(img_w_inches * printer_dpi_x)
        img_h_dev = int(img_h_inches * printer_dpi_y)

        # 计算可用的可打印区域（英寸）
        printable_w_inches = printable_w / printer_dpi_x
        printable_h_inches = printable_h / printer_dpi_y

        # 缩放以适应可打印区域
        scale_w = printable_w / img_w_dev if img_w_dev > 0 else 1
        scale_h = printable_h / img_h_dev if img_h_dev > 0 else 1
        scale = min(scale_w, scale_h, 1.0)  # 不进行放大

        print_w = int(img_w_dev * scale)
        print_h = int(img_h_dev * scale)

        # 在页面上居中
        x = offset_x + (printable_w - print_w) // 2
        y = offset_y + (printable_h - print_h) // 2

        # 如果图片需要为打印而调整大小
        if scale < 1.0:
            new_w = int(img.width * scale)
            new_h = int(img.height * scale)
            if new_w > 0 and new_h > 0:
                img = img.resize((new_w, new_h), Image.LANCZOS)

        # 开始打印任务
        hdc.StartDoc("PrintServer - Image")
        hdc.StartPage()

        # 将图片绘制到打印机 DC 上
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
# PDF 打印（通过 PyMuPDF 逐页渲染为图片）
# ---------------------------------------------------------------------------


def _print_pdf(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """通过将每页渲染为图片，再通过 GDI 打印 PDF。"""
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

            # 以目标 DPI 将页面渲染为像素图（图片）
            # 缩放因子: target_dpi / 72（PDF 默认 DPI 为 72）
            zoom = dpi_target / 72.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat)

            # 转换为 PIL Image
            from PIL import Image

            if pix.n >= 4:  # CMYK 或 RGBA
                img = Image.frombytes("RGBA", [pix.width, pix.height], pix.samples)
                img = img.convert("L")  # 转换为灰度（适用于单色打印机）
            elif pix.n == 3:  # RGB 色彩模式
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                img = img.convert("L")
            else:  # 灰度
                img = Image.frombytes("L", [pix.width, pix.height], pix.samples)

            # 保存到临时文件以供打印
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
                # 清理临时文件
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
# 文本文件打印
# ---------------------------------------------------------------------------


def _print_text(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """使用 GDI TextOut 打印纯文本文件。

    处理分页、自动换行和中日韩（CJK）文本。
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

        # 获取打印机度量参数
        printable_w = hdc.GetDeviceCaps(HORZRES)
        printable_h = hdc.GetDeviceCaps(VERTRES)
        offset_x = hdc.GetDeviceCaps(PHYSICALOFFSETX)
        offset_y = hdc.GetDeviceCaps(PHYSICALOFFSETY)
        dpi_y = hdc.GetDeviceCaps(LOGPIXELSY)

        # 选择支持中日韩（CJK）的等宽字体
        # 10 磅，按打印机 DPI 换算
        font_size = 10
        font_height = -int(font_size * dpi_y / 72)

        font = win32ui.CreateFont({
            "name": "Consolas",
            "height": font_height,
            "weight": 400,
        })
        old_font = hdc.SelectObject(font)

        # 计算每行字符数和每页行数
        # 获取所选字体的平均字符宽度
        # 对于 Consolas 10pt 在 600 DPI 打印机上的情况
        char_width = int(font_size * dpi_y / 72 * 0.6)  # 近似值
        line_height = int(font_size * dpi_y / 72 * 1.2)

        chars_per_line = max(1, (printable_w - offset_x * 2) // char_width)
        lines_per_page = max(1, (printable_h - offset_y * 2) // line_height)

        # 将文本拆分为行（同时处理 \n 和长行）
        raw_lines = text.splitlines()

        # 对每行进行自动换行
        wrapped_lines = []
        for line in raw_lines:
            if line == "":
                wrapped_lines.append("")
                continue
            while len(line) > chars_per_line:
                # 尝试在空格处断行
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
# Word 文档打印
# ---------------------------------------------------------------------------


def _print_docx(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """打印 Word 文档。

    如果 config 中 'office.use_com_print' 为 True 且 Word 可用，
    则使用 COM 自动化打印。否则提取文本内容进行打印。
    """
    cfg = get_config()
    use_com = cfg.get("office", {}).get("use_com_print", False)

    if use_com and sys.platform == "win32":
        return _print_docx_via_com(file_path, printer_name)
    else:
        return _print_docx_via_text(file_path, printer_name)


def _print_docx_via_com(file_path: str, printer_name: str) -> Tuple[bool, str]:
    """使用 Microsoft Word COM 自动化打印 .docx 文件。"""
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

        # 设置当前打印机
        word.ActivePrinter = printer_name

        # 打印（Background=False 等待打印完成）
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
    """通过提取文本内容，再以文本方式打印 .docx 文件。"""
    try:
        from docx import Document
    except ImportError:
        return False, "python-docx 库未安装"

    try:
        doc = Document(file_path)

        # 从段落中提取文本
        lines = []
        for para in doc.paragraphs:
            text = para.text
            if text.strip():
                lines.append(text)
            else:
                lines.append("")

        # 同时包含表格内容
        for table in doc.tables:
            lines.append("")  # 分隔符
            for row in table.rows:
                row_text = "  |  ".join(
                    cell.text.strip() for cell in row.cells
                )
                lines.append(row_text)

        full_text = "\n".join(lines)

        # 写入临时文本文件，再通过文本处理器打印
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
