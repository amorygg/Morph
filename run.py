"""Morph launcher — binds strictly to 127.0.0.1 on a random available port."""
from __future__ import annotations

import argparse
import random
import socket
import threading
import time
import webbrowser

import uvicorn


def pick_random_free_port(host: str = "127.0.0.1", low: int = 20000, high: int = 60000) -> int:
    """Pick a random free TCP port in [low, high] to avoid colliding with common dev ports."""
    for _ in range(80):
        port = random.randint(low, high)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
                return port
            except OSError:
                continue
    # Fallback: let the OS choose any ephemeral free port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Morph local file & document utility.")
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Optional port override. Leave unset (0) to pick a random free port.",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Do not automatically open the browser tab on startup.",
    )
    args = parser.parse_args()

    host = "127.0.0.1"
    port = args.port if args.port > 0 else pick_random_free_port(host)
    url = f"http://{host}:{port}"

    print(f"\n  Morph running locally at: {url}", flush=True)
    print("  Bound to 127.0.0.1 only (private). Press Ctrl+C to stop.\n", flush=True)

    if not args.no_open:
        def _open_browser() -> None:
            time.sleep(0.9)
            try:
                webbrowser.open(url)
            except Exception:
                pass

        threading.Thread(target=_open_browser, daemon=True).start()

    uvicorn.run("morph.app:app", host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
