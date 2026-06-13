"""API routes — file upload, queue status, printer status."""

from __future__ import annotations

from flask import Blueprint, jsonify, request, session

from server.auth import login_required
from server.models.print_task import PrintTask
from server.services.file_handler import (
    get_file_category,
    make_stored_filename,
    save_upload,
    sanitize_filename,
    validate_upload,
)
from server.services.logger import info as log_info
from server.services.logger import warning as log_warning
from server.services.printer import check_printer_status
from server.services.queue import enqueue, get_all_tasks, queue_size

api_bp = Blueprint("api", __name__, url_prefix="/api")


# ---------------------------------------------------------------------------
# File upload
# ---------------------------------------------------------------------------


@api_bp.route("/upload", methods=["POST"])
@login_required
def upload_file():
    """Handle file upload for printing.

    Expects multipart/form-data with a 'file' field.
    Validates the file, saves it, and enqueues a print task.
    """
    if "file" not in request.files:
        return jsonify({"success": False, "error": "未选择文件"}), 400

    file = request.files["file"]
    if not file or not file.filename:
        return jsonify({"success": False, "error": "文件名为空"}), 400

    original_filename = file.filename
    remote_ip = request.remote_addr or "-"

    # Read file data (Flask streams; we read into memory for validation)
    # For very large files, Flask's MAX_CONTENT_LENGTH handles rejection
    file_data = file.read()
    file_size = len(file_data)

    # Validate
    valid, error_msg, safe_name, category = validate_upload(
        original_filename=original_filename,
        file_size=file_size,
        file_data=file_data,
    )

    if not valid:
        log_warning(f"上传被拒绝: {original_filename} — {error_msg}", ip=remote_ip)
        return jsonify({"success": False, "error": error_msg}), 400

    # Save file
    stored_name = make_stored_filename(safe_name)
    stored_path = save_upload(file_data, stored_name)

    # Create print task
    task = PrintTask(
        original_filename=original_filename,
        file_type=category,
        file_size=file_size,
        stored_path=stored_path,
        uploaded_by=session.get("username", "unknown"),
    )

    # Enqueue
    ok = enqueue(task)
    if not ok:
        # Queue full
        from server.services.file_handler import delete_upload
        delete_upload(stored_path)
        return jsonify({"success": False, "error": "打印队列已满，请稍后再试"}), 429

    log_info(
        f"文件上传成功: {original_filename} ({category}, {file_size} bytes) → [{task.id}]",
        ip=remote_ip,
    )

    return jsonify({
        "success": True,
        "message": f"文件「{original_filename}」已加入打印队列",
        "task": task.to_dict(),
    })


# ---------------------------------------------------------------------------
# Queue status
# ---------------------------------------------------------------------------


@api_bp.route("/queue", methods=["GET"])
@login_required
def queue_status():
    """Return all tasks and queue metadata as JSON."""
    tasks = get_all_tasks()
    from server.services.queue import is_paused

    return jsonify({
        "tasks": tasks,
        "queue_size": queue_size(),
        "paused": is_paused(),
    })


# ---------------------------------------------------------------------------
# Printer status
# ---------------------------------------------------------------------------


@api_bp.route("/printer", methods=["GET"])
@login_required
def printer_status():
    """Return printer status as JSON."""
    status = check_printer_status()
    from server.services.queue import is_paused

    return jsonify({
        "printer": status.to_dict(),
        "queue_paused": is_paused(),
    })
