"""Morph configuration, paths, and temporary session cleanup."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DATA_DIR = BASE_DIR / ".morph_data"
TEMP_ROOT = APP_DATA_DIR / "tmp"
UPLOADS_DIR = TEMP_ROOT / "uploads"
JOBS_DIR = TEMP_ROOT / "jobs"
RECIPES_FILE = APP_DATA_DIR / "recipes.json"
WATCH_CONFIG_FILE = APP_DATA_DIR / "watch_config.json"

MAX_SESSION_AGE_SECONDS = 60 * 60 * 6  # 6 hours


def ensure_dirs() -> None:
    for d in (APP_DATA_DIR, TEMP_ROOT, UPLOADS_DIR, JOBS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def cleanup_temp_files(max_age_seconds: int = 0) -> int:
    """Delete temporary uploads/job directories older than max_age_seconds (0 = all)."""
    ensure_dirs()
    removed = 0
    now = time.time()
    for root in (UPLOADS_DIR, JOBS_DIR):
        if not root.exists():
            continue
        for entry in root.iterdir():
            try:
                age = now - entry.stat().st_mtime
                if max_age_seconds == 0 or age >= max_age_seconds:
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                pass
    return removed


def sanitize_filename(name: str, fallback: str = "file") -> str:
    """Return a safe single-segment filename."""
    base = Path(name or fallback).name
    cleaned = "".join(ch if ch.isalnum() or ch in "._- ()" else "_" for ch in base).strip(" .")
    return cleaned or fallback
