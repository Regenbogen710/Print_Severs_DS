"""Configuration loader — reads config.yaml with defaults."""

from __future__ import annotations

import os
from typing import Any, Dict, List

import yaml


# ---------------------------------------------------------------------------
# Default values
# ---------------------------------------------------------------------------

_DEFAULTS: Dict[str, Any] = {
    "server": {
        "host": "0.0.0.0",
        "port": 8080,
        "secret_key": "change-me-to-a-long-random-string-here",
    },
    "printer": {
        "name": "Lenovo LJ2205",
        "default_copies": 1,
        "page_width_mm": 210,
        "page_height_mm": 297,
        "dpi": 600,
    },
    "upload": {
        "max_size_mb": 50,
        "upload_dir": "./uploads",
        "allowed_extensions": [
            ["pdf"],
            ["png", "jpg", "jpeg", "bmp", "gif", "tiff", "tif", "webp"],
            ["docx", "doc"],
            ["txt", "csv", "log", "md"],
            ["rtf", "html", "htm"],
        ],
    },
    "queue": {
        "max_size": 100,
        "persist_state": True,
    },
    "auth": {
        "admin_user": "admin",
        "admin_password": "print123",
        "session_timeout_hours": 24,
    },
    "public_access": {
        "enabled": False,
        "whitelist_ips": [],
    },
    "logging": {
        "dir": "./logs",
        "level": "INFO",
        "max_entries_memory": 500,
    },
    "office": {
        "use_com_print": False,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base dict."""
    for key, value in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

_config_cache: Dict[str, Any] | None = None


def load_config(config_path: str = "config.yaml") -> Dict[str, Any]:
    """Load configuration from a YAML file, merging with defaults.

    The result is cached so repeated calls are free.
    """
    global _config_cache
    if _config_cache is not None:
        return _config_cache

    cfg = _DEFAULTS.copy()

    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            user_cfg = yaml.safe_load(f) or {}
        _deep_merge(cfg, user_cfg)

    # Ensure upload dir exists
    upload_dir = cfg["upload"]["upload_dir"]
    os.makedirs(upload_dir, exist_ok=True)

    # Ensure log dir exists
    log_dir = cfg["logging"]["dir"]
    os.makedirs(log_dir, exist_ok=True)

    _config_cache = cfg
    return cfg


def get_config() -> Dict[str, Any]:
    """Return the currently loaded config (loads defaults if not yet loaded)."""
    global _config_cache
    if _config_cache is None:
        return load_config()
    return _config_cache


def reload_config(config_path: str = "config.yaml") -> Dict[str, Any]:
    """Force reload configuration from disk."""
    global _config_cache
    _config_cache = None
    return load_config(config_path)


# ---- Convenience accessors ------------------------------------------------


def get_allowed_extensions() -> List[str]:
    """Flatten the allowed_extensions groups into a single list."""
    flat: List[str] = []
    for group in get_config()["upload"]["allowed_extensions"]:
        flat.extend(group)
    return flat
