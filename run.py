"""Morph launcher — binds strictly to 127.0.0.1 on a random available port."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from morph.config import APP_DATA_DIR, ensure_dirs

INSTANCE_FILE = APP_DATA_DIR / "active_instance.json"


def _configure_windows_identity() -> None:
    """Rename console window and set Windows AppUserModelID to 'Morph'."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.kernel32.SetConsoleTitleW("Morph")
    except Exception:
        pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Morph.LocalToolkit")
    except Exception:
        pass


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
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return sock.getsockname()[1]


def _find_chromium_browser() -> str | None:
    """Locate Microsoft Edge or Google Chrome for standalone --app window mode."""
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def open_morph_window(url: str, app_mode: bool = False) -> None:
    """Open Morph in standalone desktop app mode (titled 'Morph', no URL bar) or default browser."""
    if app_mode:
        browser = _find_chromium_browser()
        if browser:
            try:
                subprocess.Popen(
                    [browser, f"--app={url}", "--window-size=1280,860"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _get_running_instance_url() -> str | None:
    """If Morph is already running locally, return its live URL."""
    if not INSTANCE_FILE.exists():
        return None
    try:
        data = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
        url = data.get("url", "")
        if not url.startswith("http://127.0.0.1:"):
            return None
        with urllib.request.urlopen(f"{url}/api/health", timeout=0.6) as resp:
            if resp.status == 200:
                return url
    except Exception:
        try:
            INSTANCE_FILE.unlink(missing_ok=True)
        except OSError:
            pass
    return None


def main(argv: list[str] | None = None) -> None:
    _configure_windows_identity()
    ensure_dirs()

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
        help="Do not automatically open a window on startup.",
    )
    parser.add_argument(
        "--app",
        action="store_true",
        help="Launch Morph in standalone desktop app window mode (no browser address bar).",
    )
    args = parser.parse_args(argv)

    # Reuse existing running Morph server when launched from Windows shortcut
    if args.port == 0 and not args.no_open:
        existing = _get_running_instance_url()
        if existing:
            open_morph_window(existing, app_mode=args.app)
            return

    host = "127.0.0.1"
    port = args.port if args.port > 0 else pick_random_free_port(host)
    url = f"http://{host}:{port}"

    if sys.stdout is not None:
        print(f"\n  Morph running locally at: {url}", flush=True)
        print("  Bound to 127.0.0.1 only (private). Press Ctrl+C to stop.\n", flush=True)

    INSTANCE_FILE.write_text(json.dumps({"url": url, "pid": os.getpid()}), encoding="utf-8")

    if not args.no_open:
        def _launch_ui() -> None:
            for _ in range(40):
                try:
                    with urllib.request.urlopen(f"{url}/api/health", timeout=0.3) as r:
                        if r.status == 200:
                            break
                except Exception:
                    time.sleep(0.15)
            open_morph_window(url, app_mode=args.app)

        threading.Thread(target=_launch_ui, daemon=True).start()

    try:
        # Disable uvicorn default logging config when stdout/stderr is None (pythonw.exe)
        log_cfg = None if sys.stdout is None else uvicorn.config.LOGGING_CONFIG
        uvicorn.run("morph.app:app", host=host, port=port, log_level="warning", log_config=log_cfg)
    finally:
        try:
            if INSTANCE_FILE.exists():
                data = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
                if data.get("pid") == os.getpid():
                    INSTANCE_FILE.unlink(missing_ok=True)
        except Exception:
            pass


if __name__ == "__main__":
    main()
