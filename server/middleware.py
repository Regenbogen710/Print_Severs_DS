"""安全中间件 — IP 白名单、请求日志、路径清理。"""

from __future__ import annotations

import ipaddress
from typing import List

from flask import Flask, Request, abort, request

from server.config import get_config
from server.services.logger import info as log_info
from server.services.logger import warning as log_warning

# ---------------------------------------------------------------------------
# 局域网 IP 范围
# ---------------------------------------------------------------------------

_LAN_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),    # 本地主机
    ipaddress.ip_network("169.254.0.0/16"),  # 链路本地
]


def _is_lan_ip(ip_str: str) -> bool:
    """检查 IP 地址是否属于局域网范围。"""
    try:
        addr = ipaddress.ip_address(ip_str)
        for network in _LAN_NETWORKS:
            if addr in network:
                return True
        return False
    except ValueError:
        return False


def _is_whitelisted(ip_str: str, whitelist: List[str]) -> bool:
    """检查 IP 是否在白名单中（精确匹配或 CIDR 表示法）。"""
    try:
        addr = ipaddress.ip_address(ip_str)
        for entry in whitelist:
            try:
                # 尝试 CIDR 表示法
                net = ipaddress.ip_network(entry, strict=False)
                if addr in net:
                    return True
            except ValueError:
                # 尝试精确匹配
                if ip_str == entry:
                    return True
        return False
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Flask before_request 处理器
# ---------------------------------------------------------------------------


def register_middleware(app: Flask):
    """在 Flask 应用上注册所有中间件钩子。"""

    @app.before_request
    def ip_whitelist_check():
        """在处理每个请求之前检查 IP 访问权限。

        逻辑：
        - 静态文件始终允许（不会泄露敏感信息）
        - 登录页面始终可访问
        - 局域网 IP 始终允许（当公网访问禁用时或用于局域网访问）
        - 如果启用了公网访问，非局域网 IP 必须在白名单中
        """
        # 跳过静态文件
        if request.path.startswith("/static/"):
            return

        remote_ip = request.remote_addr or "unknown"
        cfg = get_config()
        public_cfg = cfg.get("public_access", {})

        # 局域网 IP 始终允许
        if _is_lan_ip(remote_ip):
            return

        # 非局域网 IP — 检查是否启用了公网访问
        if not public_cfg.get("enabled", False):
            log_warning(f"拒绝公网访问 (公网访问未启用): {remote_ip}", ip=remote_ip)
            abort(403, description="公网访问未启用")

        # 公网访问已启用 — 检查白名单
        whitelist = public_cfg.get("whitelist_ips", [])
        if not _is_whitelisted(remote_ip, whitelist):
            log_warning(f"拒绝访问 (IP 不在白名单): {remote_ip}", ip=remote_ip)
            abort(403, description="IP 地址不在白名单中")

    @app.before_request
    def log_request():
        """记录所有非静态资源的请求。"""
        if request.path.startswith("/static/"):
            return

        remote_ip = request.remote_addr or "-"
        # 对常规轮询端点使用 DEBUG 级别以减少日志噪音
        if request.path in ("/api/queue", "/api/printer"):
            return  # 轮询端点 — 记录每次请求日志太嘈杂
        log_info(f"{request.method} {request.path}", ip=remote_ip)

    @app.after_request
    def security_headers(response):
        """为所有响应添加安全头。"""
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Server"] = ""  # 隐藏服务器身份
        return response


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def get_client_ip() -> str:
    """获取真实的客户端 IP，考虑代理头信息。"""
    # 检查常见的代理头
    for header in ("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP"):
        value = request.headers.get(header)
        if value:
            # X-Forwarded-For 可能包含多个 IP；取第一个
            return value.split(",")[0].strip()
    return request.remote_addr or "unknown"
