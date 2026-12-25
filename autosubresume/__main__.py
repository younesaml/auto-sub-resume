"""Start Auto Sub Resume:  python -m autosubresume   (or double-click start.command / start.bat)"""

from __future__ import annotations

import argparse
import threading
import webbrowser

from . import APP_NAME
from .server import serve


def main() -> int:
    parser = argparse.ArgumentParser(prog="autosubresume", description=f"Start {APP_NAME}.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="Don't open the browser automatically")
    args = parser.parse_args()

    server, url, _app = serve(args.port)
    print(f"\n  {APP_NAME} is running at {url}")
    print("  Keep this window open while you use it. To stop, close it or press Ctrl+C.\n")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped. See you next time!")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
