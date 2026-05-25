"""MoneyPrinter — Viral Shorts Video Generator.

Usage:
    python run.py              # Start the web server
    python run.py --port 8080  # Custom port
"""

import argparse
import sys
from pathlib import Path

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="MoneyPrinter — Viral Shorts Generator")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload (dev mode)")
    args = parser.parse_args()

    print(f"""
+==========================================+
|       MONEY PRINTER v3.0                 |
|       Viral Shorts Video Generator       |
+==========================================+
|  Open: http://{args.host}:{args.port}
|  API:  http://{args.host}:{args.port}/docs
+==========================================+
    """)

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
