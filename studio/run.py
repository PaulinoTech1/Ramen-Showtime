#!/usr/bin/env python3
"""One-command launcher for Ramen Showtime Studio."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure repo root is on sys.path when invoked as `python3 studio/run.py`
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Ramen Showtime Studio local server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload for development")
    args = parser.parse_args()

    import uvicorn

    print(f"Ramen Showtime Studio -> http://{args.host}:{args.port}")
    uvicorn.run("studio.server:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
