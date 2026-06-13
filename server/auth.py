"""Authentication module — session-based login with decorators.

Simple single-user auth (admin_user / admin_password from config).
All users share the same credentials for simplicity.
"""

from __future__ import annotations

import functools
import time
from collections import defaultdict
from typing import Callable, Dict, List

from flask import redirect, request, session, url_for
from flask import current_app as app

from server.config import get_config
from server.services.logger import info as log_info
from server.services.logger import warning as log_warning

# ---------------------------------------------------------------------------
# Rate limiting (simple in-memory)
# ---------------------------------------------------------------------------

_MAX_LOGIN_ATTEMPTS = 10
_LOGIN_WINDOW_SECONDS = 300  # 5 minutes
_attempts: Dict[str, List[float]] = defaultdict(list)


def _cleanup_old_attempts():
    """Remove expired login attempts from tracking."""
    now = time.time()
    cutoff = now - _LOGIN_WINDOW_SECONDS
    for ip in list(_attempts.keys()):
        _attempts[ip] = [t for t in _attempts[ip] if t > cutoff]
        if not _attempts[ip]:
            del _attempts[ip]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def check_login(username: str, password: str, remote_ip: str) -> tuple[bool, str]:
    """Validate login credentials.

    Returns (success, message).
    """
    _cleanup_old_attempts()

    # Check rate limit
    attempts = len(_attempts.get(remote_ip, []))
    if attempts >= _MAX_LOGIN_ATTEMPTS:
        remaining = int(_LOGIN_WINDOW_SECONDS - (time.time() - _attempts[remote_ip][0]))
        return False, f"登录尝试次数过多，请等待 {max(0, remaining)} 秒"

    cfg = get_config()
    admin_user = cfg["auth"]["admin_user"]
    admin_password = cfg["auth"]["admin_password"]

    if username == admin_user and password == admin_password:
        # Clear attempts on success
        _attempts.pop(remote_ip, None)
        session["logged_in"] = True
        session["username"] = username
        session["login_time"] = time.time()
        session.permanent = True
        log_info(f"用户登录成功: {username}", ip=remote_ip)
        return True, "登录成功"

    # Track failed attempt
    _attempts[remote_ip].append(time.time())
    remaining = _MAX_LOGIN_ATTEMPTS - len(_attempts[remote_ip])
    log_warning(f"登录失败: 用户='{username}'", ip=remote_ip)
    return False, f"用户名或密码错误，剩余尝试次数: {remaining}"


def logout():
    """Clear the current session."""
    username = session.get("username", "unknown")
    ip = request.remote_addr or "-"
    session.clear()
    log_info(f"用户登出: {username}", ip=ip)


def is_logged_in() -> bool:
    """Check if the current session is authenticated and not expired."""
    if not session.get("logged_in"):
        return False

    login_time = session.get("login_time", 0)
    timeout_hours = get_config()["auth"]["session_timeout_hours"]
    max_age = timeout_hours * 3600

    if time.time() - login_time > max_age:
        session.clear()
        return False

    return True


# ---------------------------------------------------------------------------
# Decorators
# ---------------------------------------------------------------------------


def login_required(fn: Callable) -> Callable:
    """Decorator: require authenticated session.

    Redirects to /login if not logged in.
    For API routes, returns JSON 401.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_logged_in():
            # API routes return JSON
            if request.path.startswith("/api/"):
                return {"error": "未登录"}, 401
            return redirect(url_for("web.login_page"))
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn: Callable) -> Callable:
    """Decorator: require admin authenticated session.

    Same as @login_required — all authenticated users are admins.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_logged_in():
            if request.path.startswith("/api/"):
                return {"error": "需要管理员权限"}, 401
            return redirect(url_for("web.login_page"))
        return fn(*args, **kwargs)

    return wrapper


def localhost_required(fn: Callable) -> Callable:
    """Decorator: restrict route to localhost (127.0.0.1 / ::1) only.

    This is used for admin management operations (pause, resume, delete).
    Even authenticated requests from LAN/public are rejected.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        remote_ip = request.remote_addr or ""
        if remote_ip not in ("127.0.0.1", "::1", "localhost"):
            log_warning(
                f"拒绝非本地管理操作: {request.method} {request.path}",
                ip=remote_ip,
            )
            return {"error": "管理操作仅允许从本机 (localhost) 执行"}, 403
        return fn(*args, **kwargs)

    return wrapper
