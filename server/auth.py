"""认证模块 — 基于会话的登录与装饰器。

简单的单用户认证（从配置读取 admin_user / admin_password）。
为简化起见，所有用户共享同一套凭据。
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
# 速率限制（简单的内存存储）
# ---------------------------------------------------------------------------

_MAX_LOGIN_ATTEMPTS = 10
_LOGIN_WINDOW_SECONDS = 300  # 5 分钟
_attempts: Dict[str, List[float]] = defaultdict(list)


def _cleanup_old_attempts():
    """从跟踪记录中移除过期的登录尝试。"""
    now = time.time()
    cutoff = now - _LOGIN_WINDOW_SECONDS
    for ip in list(_attempts.keys()):
        _attempts[ip] = [t for t in _attempts[ip] if t > cutoff]
        if not _attempts[ip]:
            del _attempts[ip]


# ---------------------------------------------------------------------------
# 公共 API
# ---------------------------------------------------------------------------


def check_login(username: str, password: str, remote_ip: str) -> tuple[bool, str]:
    """验证登录凭据。

    返回 (success, message) 元组。
    """
    _cleanup_old_attempts()

    # 检查速率限制
    attempts = len(_attempts.get(remote_ip, []))
    if attempts >= _MAX_LOGIN_ATTEMPTS:
        remaining = int(_LOGIN_WINDOW_SECONDS - (time.time() - _attempts[remote_ip][0]))
        return False, f"登录尝试次数过多，请等待 {max(0, remaining)} 秒"

    cfg = get_config()
    admin_user = cfg["auth"]["admin_user"]
    admin_password = cfg["auth"]["admin_password"]

    if username == admin_user and password == admin_password:
        # 登录成功后清除尝试记录
        _attempts.pop(remote_ip, None)
        session["logged_in"] = True
        session["username"] = username
        session["login_time"] = time.time()
        session.permanent = True
        log_info(f"用户登录成功: {username}", ip=remote_ip)
        return True, "登录成功"

    # 记录失败的尝试
    _attempts[remote_ip].append(time.time())
    remaining = _MAX_LOGIN_ATTEMPTS - len(_attempts[remote_ip])
    log_warning(f"登录失败: 用户='{username}'", ip=remote_ip)
    return False, f"用户名或密码错误，剩余尝试次数: {remaining}"


def logout():
    """清除当前会话。"""
    username = session.get("username", "unknown")
    ip = request.remote_addr or "-"
    session.clear()
    log_info(f"用户登出: {username}", ip=ip)


def is_logged_in() -> bool:
    """检查当前会话是否已认证且未过期。"""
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
# 装饰器
# ---------------------------------------------------------------------------


def login_required(fn: Callable) -> Callable:
    """装饰器：要求已认证的会话。

    如果未登录则重定向到 /login。
    对于 API 路由，返回 JSON 401。
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_logged_in():
            # API 路由返回 JSON
            if request.path.startswith("/api/"):
                return {"error": "未登录"}, 401
            return redirect(url_for("web.login_page"))
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn: Callable) -> Callable:
    """装饰器：要求管理员已认证的会话。

    与 @login_required 相同 — 所有已认证用户都是管理员。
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
    """装饰器：限制路由仅允许本地主机 (127.0.0.1 / ::1) 访问。

    用于管理操作（暂停、恢复、删除）。
    即使是来自局域网/公网的已认证请求也会被拒绝。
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
