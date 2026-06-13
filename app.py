#!/usr/bin/env python3
"""Print Server — Entry Point

Starts the Flask web server for the Lenovo LJ2205 print service.

Usage:
    python app.py                  # Default: config.yaml, 0.0.0.0:8080
    python app.py --host 127.0.0.1 # Local only
    python app.py --port 9090      # Custom port
    python app.py --config prod.yaml  # Custom config file
"""

from __future__ import annotations

import argparse
import io
import sys

# Fix Windows console encoding for CJK output
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def main():
    parser = argparse.ArgumentParser(
        description="Print Server for Lenovo LJ2205",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python app.py                           # Start with defaults
  python app.py --host 127.0.0.1 --port 9090
  python app.py --config prod.yaml
        """,
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Bind address (default: from config.yaml or 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Bind port (default: from config.yaml or 8080)",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to config.yaml (default: config.yaml)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="Enable Flask debug mode (NOT for production)",
    )

    args = parser.parse_args()

    # ---- Create app ----
    from server.app import create_app

    app = create_app(config_path=args.config)

    # ---- Determine host/port ----
    from server.config import get_config

    cfg = get_config()
    host = args.host or cfg["server"]["host"]
    port = args.port or cfg["server"]["port"]

    # ---- Print startup banner ----
    print()
    print("=" * 60)
    print("  [Print Server] 打印服务端 — Print Server")
    print("=" * 60)
    print(f"  打印机:  {cfg['printer']['name']}")
    print(f"  监听地址: http://{host}:{port}")
    print(f"  局域网:    http://localhost:{port}")
    print(f"  配置文件: {args.config}")
    print(f"  调试模式: {'开启' if args.debug else '关闭'}")
    print("-" * 60)
    print("  默认账号: admin / print123")
    print("  请立即修改 config.yaml 中的密码！")
    print("=" * 60)
    print()

    # ---- Run ----
    try:
        app.run(
            host=host,
            port=port,
            debug=args.debug,
            threaded=True,
            use_reloader=False,  # Disable reloader to avoid double worker start
        )
    except KeyboardInterrupt:
        print("\n正在关闭...")

        # Graceful shutdown
        from server.services.queue import stop_worker
        from server.services.logger import info as log_info

        log_info("Print Server 正在关闭")
        stop_worker()
        print("Print Server 已停止。")
        sys.exit(0)


if __name__ == "__main__":
    main()
