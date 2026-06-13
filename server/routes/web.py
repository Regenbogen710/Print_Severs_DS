"""网页路由 — 提供 HTML 页面服务。"""

from __future__ import annotations

from flask import Blueprint, redirect, render_template, request, session, url_for

from server.auth import check_login, is_logged_in, login_required, logout
from server.services.logger import get_recent_logs
from server.services.printer import check_printer_status
from server.services.queue import get_all_tasks, is_paused, queue_size

web_bp = Blueprint("web", __name__)


# ---------------------------------------------------------------------------
# 登录页面
# ---------------------------------------------------------------------------


@web_bp.route("/login", methods=["GET", "POST"])
def login_page():
    """登录表单页面。"""
    error = None

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        remote_ip = request.remote_addr or "-"

        success, message = check_login(username, password, remote_ip)
        if success:
            next_url = request.args.get("next", url_for("web.index"))
            return redirect(next_url)
        else:
            error = message

    # 如果已登录，重定向到首页
    if is_logged_in():
        return redirect(url_for("web.index"))

    return render_template("login.html", error=error)


# ---------------------------------------------------------------------------
# 登出
# ---------------------------------------------------------------------------


@web_bp.route("/logout")
def logout_page():
    """清除会话并重定向到登录页。"""
    logout()
    return redirect(url_for("web.login_page"))


# ---------------------------------------------------------------------------
# 主页面 — 文件上传 + 队列
# ---------------------------------------------------------------------------


@web_bp.route("/")
@login_required
def index():
    """主页面，包含文件上传和打印队列。"""
    tasks = get_all_tasks()
    paused = is_paused()
    qsize = queue_size()

    # 获取打印机状态用于页面展示
    printer_status = check_printer_status()

    return render_template(
        "index.html",
        tasks=tasks,
        paused=paused,
        queue_size=qsize,
        printer_status=printer_status.to_dict(),
        username=session.get("username", ""),
    )


# ---------------------------------------------------------------------------
# 管理面板
# ---------------------------------------------------------------------------


@web_bp.route("/admin")
@login_required
def admin_page():
    """管理员管理页面。"""
    tasks = get_all_tasks()
    paused = is_paused()
    qsize = queue_size()
    printer_status = check_printer_status()
    logs = get_recent_logs(50)

    return render_template(
        "admin.html",
        tasks=tasks,
        paused=paused,
        queue_size=qsize,
        printer_status=printer_status.to_dict(),
        logs=logs,
        username=session.get("username", ""),
    )
