"""Flask 应用工厂。

创建并配置 Flask 应用，注册蓝图和中间件。
"""

from __future__ import annotations

import os
import sys
from datetime import timedelta

from flask import Flask

from server.config import get_config


def create_app(config_path: str = "config.yaml") -> Flask:
    """创建并配置 Flask 应用。

    参数:
        config_path: config.yaml 的文件路径。

    返回:
        一个完全配置好的 Flask 应用实例。
    """
    # 首先加载配置
    # （导入 config 会加载默认值；我们显式调用 load_config）
    from server.config import load_config

    cfg = load_config(config_path)

    app = Flask(
        __name__,
        template_folder=os.path.join(os.path.dirname(__file__), "..", "templates"),
        static_folder=os.path.join(os.path.dirname(__file__), "..", "static"),
    )

    # ---- 基础 Flask 配置 ----
    app.config["SECRET_KEY"] = cfg["server"]["secret_key"]
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(
        hours=cfg["auth"]["session_timeout_hours"]
    )
    app.config["MAX_CONTENT_LENGTH"] = (
        cfg["upload"]["max_size_mb"] + 1
    ) * 1024 * 1024  # +1MB 缓冲，用于表单开销
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_HTTPONLY"] = True

    # ---- 模板上下文处理器 ----
    @app.context_processor
    def inject_status_helpers():
        """使状态显示辅助函数在所有模板中可用。"""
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

    # ---- 注册中间件 ----
    from server.middleware import register_middleware

    register_middleware(app)

    # ---- 注册蓝图 ----
    from server.routes.web import web_bp
    from server.routes.api import api_bp
    from server.routes.admin import admin_bp

    app.register_blueprint(web_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)

    # ---- 错误处理器 ----
    @app.errorhandler(413)
    def too_large(e):
        return {"success": False, "error": "文件过大，超出服务器限制"}, 413

    @app.errorhandler(403)
    def forbidden(e):
        return {"success": False, "error": str(e.description) if e.description else "禁止访问"}, 403

    @app.errorhandler(404)
    def not_found(e):
        return {"success": False, "error": "页面不存在"}, 404

    # ---- 初始化服务 ----
    with app.app_context():
        _init_services(app)

    return app


def _init_services(app: Flask):
    """初始化后台服务（队列工作线程、状态恢复）。"""
    cfg = get_config()

    # 导入服务模块
    from server.services.queue import (
        restore_state,
        set_state_change_callback,
        start_worker,
    )
    from server.services.printer import check_printer_status
    from server.services.logger import info as log_info
    from server.services.logger import warning as log_warning

    # 从磁盘恢复队列状态
    restore_state()

    # 启动后台工作线程
    start_worker()

    # 启动时检查打印机状态
    printer_name = cfg["printer"]["name"]
    status = check_printer_status(printer_name)
    if status.ready:
        log_info(f"打印机 {printer_name} 就绪")
    else:
        log_warning(f"打印机 {printer_name} 状态异常: {status.status_text}")

    # 可选：设置 SSE 或 WebSocket 通知的回调
    # （未实现 — 改用轮询方式）

    log_info("Print Server 初始化完成")
