"""Security middleware — IP whitelist, request logging, path sanitization."""

from __future__ import annotations

import ipaddress
from typing import List

from flask import Flask, Request, abort, request

from server.config import get_config
from server.services.logger import info as log_info
from server.services.logger import warning as log_warning

# ---------------------------------------------------------------------------
# LAN IP ranges
# ---------------------------------------------------------------------------

_LAN_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),    # localhost
    ipaddress.ip_network("169.254.0.0/16"),  # link-local
]


def _is_lan_ip(ip_str: str) -> bool:
    """Check if an IP address belongs to a LAN range."""
    try:
        addr = ipaddress.ip_address(ip_str)
        for network in _LAN_NETWORKS:
            if addr in network:
                return True
        return False
    except ValueError:
        return False


def _is_whitelisted(ip_str: str, whitelist: List[str]) -> bool:
    """Check if an IP is in the whitelist (exact match or CIDR)."""
    try:
        addr = ipaddress.ip_address(ip_str)
        for entry in whitelist:
            try:
                # Try CIDR notation
                net = ipaddress.ip_network(entry, strict=False)
                if addr in net:
                    return True
            except ValueError:
                # Try exact match
                if ip_str == entry:
                    return True
        return False
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Flask before_request handler
# ---------------------------------------------------------------------------


def register_middleware(app: Flask):
    """Register all middleware hooks on the Flask app."""

    @app.before_request
    def ip_whitelist_check():
        """Check IP access before processing each request.

        Logic:
        - Static files are always allowed (they don't leak sensitive info)
        - Login page is always accessible
        - LAN IPs are always allowed (when public_access is disabled or for LAN access)
        - If public_access is enabled, non-LAN IPs must be in the whitelist
        """
        # Skip static files
        if request.path.startswith("/static/"):
            return

        remote_ip = request.remote_addr or "unknown"
        cfg = get_config()
        public_cfg = cfg.get("public_access", {})

        # LAN IPs always allowed
        if _is_lan_ip(remote_ip):
            return

        # Non-LAN IP — check if public access is enabled
        if not public_cfg.get("enabled", False):
            log_warning(f"拒绝公网访问 (公网访问未启用): {remote_ip}", ip=remote_ip)
            abort(403, description="公网访问未启用")

        # Public access enabled — check whitelist
        whitelist = public_cfg.get("whitelist_ips", [])
        if not _is_whitelisted(remote_ip, whitelist):
            log_warning(f"拒绝访问 (IP 不在白名单): {remote_ip}", ip=remote_ip)
            abort(403, description="IP 地址不在白名单中")

    @app.before_request
    def log_request():
        """Log all non-static requests."""
        if request.path.startswith("/static/"):
            return

        remote_ip = request.remote_addr or "-"
        # Use DEBUG level for routine polling endpoints to reduce noise
        if request.path in ("/api/queue", "/api/printer"):
            return  # Polling — too noisy to log every request
        log_info(f"{request.method} {request.path}", ip=remote_ip)

    @app.after_request
    def security_headers(response):
        """Add security headers to all responses."""
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Server"] = ""  # Hide server identity
        return response


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------


def get_client_ip() -> str:
    """Get the real client IP, considering proxy headers."""
    # Check common proxy headers
    for header in ("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP"):
        value = request.headers.get(header)
        if value:
            # X-Forwarded-For may contain multiple IPs; take the first
            return value.split(",")[0].strip()
    return request.remote_addr or "unknown"
