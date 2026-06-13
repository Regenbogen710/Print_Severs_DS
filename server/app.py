"""Flask application factory.

Creates and configures the Flask app, registers blueprints and middleware.
"""

from __future__ import annotations

import os
import sys
from datetime import timedelta

from flask import Flask

from server.config import get_config


def create_app(config_path: str = "config.yaml") -> Flask:
    """Create and configure the Flask application.

    Args:
        config_path: Path to config.yaml.

    Returns:
        A fully configured Flask application instance.
    """
    # Load configuration first
    # (importing config loads defaults; we call load_config explicitly)
    from server.config import load_config

    cfg = load_config(config_path)

    app = Flask(
        __name__,
        template_folder=os.path.join(os.path.dirname(__file__), "..", "templates"),
        static_folder=os.path.join(os.path.dirname(__file__), "..", "static"),
    )

    # ---- Basic Flask config ----
    app.config["SECRET_KEY"] = cfg["server"]["secret_key"]
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(
        hours=cfg["auth"]["session_timeout_hours"]
    )
    app.config["MAX_CONTENT_LENGTH"] = (
        cfg["upload"]["max_size_mb"] + 1
    ) * 1024 * 1024  # +1MB buffer for form overhead
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_HTTPONLY"] = True

    # ---- Template context processors ----
    @app.context_processor
    def inject_status_helpers():
        """Make status display helpers available in all templates."""
        def status_label(status: str) -> str:
            labels = {
                "pending": "等待中",
                "printing": "打印中",
                "completed": "已完成",
                "failed": "失败",
                "cancelled": "已取消",
            }
            return labels.get(status, status)

        def status_badge(status: str) -> str:
            badges = {
                "pending": "bg-secondary",
                "printing": "bg-info",
                "completed": "bg-success",
                "failed": "bg-danger",
                "cancelled": "bg-warning text-dark",
            }
            return badges.get(status, "bg-secondary")

        return {
            "status_label": status_label,
            "status_badge": status_badge,
        }

    # ---- Register middleware ----
    from server.middleware import register_middleware

    register_middleware(app)

    # ---- Register blueprints ----
    from server.routes.web import web_bp
    from server.routes.api import api_bp
    from server.routes.admin import admin_bp

    app.register_blueprint(web_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)

    # ---- Error handlers ----
    @app.errorhandler(413)
    def too_large(e):
        return {"success": False, "error": "文件过大，超出服务器限制"}, 413

    @app.errorhandler(403)
    def forbidden(e):
        return {"success": False, "error": str(e.description) if e.description else "禁止访问"}, 403

    @app.errorhandler(404)
    def not_found(e):
        return {"success": False, "error": "页面不存在"}, 404

    # ---- Initialize services ----
    with app.app_context():
        _init_services(app)

    return app


def _init_services(app: Flask):
    """Initialize background services (queue worker, state restore)."""
    cfg = get_config()

    # Import services
    from server.services.queue import (
        restore_state,
        set_state_change_callback,
        start_worker,
    )
    from server.services.printer import check_printer_status
    from server.services.logger import info as log_info
    from server.services.logger import warning as log_warning

    # Restore queue state from disk
    restore_state()

    # Start background worker
    start_worker()

    # Check printer at startup
    printer_name = cfg["printer"]["name"]
    status = check_printer_status(printer_name)
    if status.ready:
        log_info(f"打印机 {printer_name} 就绪")
    else:
        log_warning(f"打印机 {printer_name} 状态异常: {status.status_text}")

    # Optional: set up callback for SSE or WebSocket notifications
    # (not implemented — polling used instead)

    log_info("Print Server 初始化完成")
