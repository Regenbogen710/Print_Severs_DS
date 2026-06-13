"""Admin API routes — pause, resume, delete tasks.

IMPORTANT: These routes are restricted to localhost (127.0.0.1).
Even authenticated users from LAN cannot access them.
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from server.auth import admin_required, localhost_required
from server.services.logger import get_recent_logs
from server.services.logger import info as log_info
from server.services.printer import check_printer_status
from server.services.queue import (
    cancel_task,
    clear_completed,
    delete_task,
    get_all_tasks,
    get_task,
    is_paused,
    pause,
    resume,
    queue_size,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")


# ---------------------------------------------------------------------------
# Pause
# ---------------------------------------------------------------------------


@admin_bp.route("/pause", methods=["POST"])
@admin_required
@localhost_required
def pause_queue():
    """Pause the print queue."""
    reason = request.json.get("reason", "管理员手动暂停") if request.is_json else "管理员手动暂停"
    msg = pause(reason)
    log_info(f"管理员操作: {msg}", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": msg, "paused": True})


# ---------------------------------------------------------------------------
# Resume
# ---------------------------------------------------------------------------


@admin_bp.route("/resume", methods=["POST"])
@admin_required
@localhost_required
def resume_queue():
    """Resume the print queue.

    Checks printer status before resuming.
    """
    # Pre-check printer status
    status = check_printer_status()
    if not status.ready:
        return jsonify({
            "success": False,
            "error": f"无法恢复: 打印机状态异常 — {status.status_text}",
            "printer": status.to_dict(),
        }), 400

    msg = resume()
    log_info(f"管理员操作: {msg}", ip=request.remote_addr or "-")
    return jsonify({
        "success": True,
        "message": msg,
        "paused": False,
        "printer": status.to_dict(),
    })


# ---------------------------------------------------------------------------
# Cancel / Delete task
# ---------------------------------------------------------------------------


@admin_bp.route("/task/<task_id>/cancel", methods=["POST"])
@admin_required
@localhost_required
def cancel_print_task(task_id: str):
    """Cancel a pending print task."""
    ok = cancel_task(task_id)
    if not ok:
        return jsonify({"success": False, "error": "任务不存在或无法取消（只能取消等待中的任务）"}), 404

    log_info(f"管理员取消任务: [{task_id}]", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": "任务已取消"})


@admin_bp.route("/task/<task_id>", methods=["DELETE"])
@admin_required
@localhost_required
def delete_print_task(task_id: str):
    """Delete a task entirely (removes from history and cleans up files)."""
    ok = delete_task(task_id)
    if not ok:
        return jsonify({"success": False, "error": "任务不存在"}), 404

    log_info(f"管理员删除任务: [{task_id}]", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": "任务已删除"})


# ---------------------------------------------------------------------------
# Clear completed
# ---------------------------------------------------------------------------


@admin_bp.route("/clear-completed", methods=["POST"])
@admin_required
@localhost_required
def clear_completed_tasks():
    """Clear all completed and cancelled tasks from history."""
    count = clear_completed()
    log_info(f"管理员清除已完成任务: {count} 个", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": f"已清除 {count} 个任务", "count": count})


# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------


@admin_bp.route("/logs", methods=["GET"])
@admin_required
@localhost_required
def view_logs():
    """Return recent log entries."""
    count = request.args.get("count", 100, type=int)
    logs = get_recent_logs(min(count, 500))
    return jsonify({"logs": logs})


# ---------------------------------------------------------------------------
# Full queue state (for admin panel)
# ---------------------------------------------------------------------------


@admin_bp.route("/state", methods=["GET"])
@admin_required
@localhost_required
def full_state():
    """Return complete server state for admin panel."""
    from server.services.printer import check_printer_status as ps

    printer_status = ps()
    return jsonify({
        "paused": is_paused(),
        "queue_size": queue_size(),
        "tasks": get_all_tasks(),
        "printer": printer_status.to_dict(),
    })
