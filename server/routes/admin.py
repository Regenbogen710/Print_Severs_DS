"""管理 API 路由 — 暂停、恢复、删除任务。

重要：这些路由仅限于本地主机 (127.0.0.1) 访问。
即使是局域网内的已认证用户也无法访问。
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
# 暂停
# ---------------------------------------------------------------------------


@admin_bp.route("/pause", methods=["POST"])
@admin_required
@localhost_required
def pause_queue():
    """暂停打印队列。"""
    reason = request.json.get("reason", "管理员手动暂停") if request.is_json else "管理员手动暂停"
    msg = pause(reason)
    log_info(f"管理员操作: {msg}", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": msg, "paused": True})


# ---------------------------------------------------------------------------
# 恢复
# ---------------------------------------------------------------------------


@admin_bp.route("/resume", methods=["POST"])
@admin_required
@localhost_required
def resume_queue():
    """恢复打印队列。

    在恢复之前检查打印机状态。
    """
    # 预先检查打印机状态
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
# 取消 / 删除任务
# ---------------------------------------------------------------------------


@admin_bp.route("/task/<task_id>/cancel", methods=["POST"])
@admin_required
@localhost_required
def cancel_print_task(task_id: str):
    """取消一个等待中的打印任务。"""
    ok = cancel_task(task_id)
    if not ok:
        return jsonify({"success": False, "error": "任务不存在或无法取消（只能取消等待中的任务）"}), 404

    log_info(f"管理员取消任务: [{task_id}]", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": "任务已取消"})


@admin_bp.route("/task/<task_id>", methods=["DELETE"])
@admin_required
@localhost_required
def delete_print_task(task_id: str):
    """彻底删除一个任务（从历史记录中移除并清理文件）。"""
    ok = delete_task(task_id)
    if not ok:
        return jsonify({"success": False, "error": "任务不存在"}), 404

    log_info(f"管理员删除任务: [{task_id}]", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": "任务已删除"})


# ---------------------------------------------------------------------------
# 清除已完成任务
# ---------------------------------------------------------------------------


@admin_bp.route("/clear-completed", methods=["POST"])
@admin_required
@localhost_required
def clear_completed_tasks():
    """从历史记录中清除所有已完成和已取消的任务。"""
    count = clear_completed()
    log_info(f"管理员清除已完成任务: {count} 个", ip=request.remote_addr or "-")
    return jsonify({"success": True, "message": f"已清除 {count} 个任务", "count": count})


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------


@admin_bp.route("/logs", methods=["GET"])
@admin_required
@localhost_required
def view_logs():
    """返回最近的日志条目。"""
    count = request.args.get("count", 100, type=int)
    logs = get_recent_logs(min(count, 500))
    return jsonify({"logs": logs})


# ---------------------------------------------------------------------------
# 完整队列状态（供管理面板使用）
# ---------------------------------------------------------------------------


@admin_bp.route("/state", methods=["GET"])
@admin_required
@localhost_required
def full_state():
    """返回完整的服务器状态供管理面板使用。"""
    from server.services.printer import check_printer_status as ps

    printer_status = ps()
    return jsonify({
        "paused": is_paused(),
        "queue_size": queue_size(),
        "tasks": get_all_tasks(),
        "printer": printer_status.to_dict(),
    })
