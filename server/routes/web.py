"""Web page routes — serve HTML pages."""

from __future__ import annotations

from flask import Blueprint, redirect, render_template, request, session, url_for

from server.auth import check_login, is_logged_in, login_required, logout
from server.services.logger import get_recent_logs
from server.services.printer import check_printer_status
from server.services.queue import get_all_tasks, is_paused, queue_size

web_bp = Blueprint("web", __name__)


# ---------------------------------------------------------------------------
# Login page
# ---------------------------------------------------------------------------


@web_bp.route("/login", methods=["GET", "POST"])
def login_page():
    """Login form page."""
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

    # If already logged in, redirect to index
    if is_logged_in():
        return redirect(url_for("web.index"))

    return render_template("login.html", error=error)


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------


@web_bp.route("/logout")
def logout_page():
    """Clear session and redirect to login."""
    logout()
    return redirect(url_for("web.login_page"))


# ---------------------------------------------------------------------------
# Main page — upload + queue
# ---------------------------------------------------------------------------


@web_bp.route("/")
@login_required
def index():
    """Main page with file upload and print queue."""
    tasks = get_all_tasks()
    paused = is_paused()
    qsize = queue_size()

    # Get printer status for display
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
# Admin panel
# ---------------------------------------------------------------------------


@web_bp.route("/admin")
@login_required
def admin_page():
    """Admin management page."""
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
