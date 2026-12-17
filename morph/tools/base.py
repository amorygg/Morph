"""Base abstractions and shared utilities for Morph tools."""
from __future__ import annotations

import os
import subprocess
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


class CancellationError(Exception):
    """Raised when a user cancels an active job."""


class ToolError(Exception):
    """User-facing error with an actionable fix hint."""

    def __init__(self, message: str, fix: str = "", code: str = "error") -> None:
        super().__init__(message)
        self.message = message
        self.fix = fix
        self.code = code  # e.g. "password_required"


@dataclass
class ToolOption:
    name: str
    label: str
    type: str = "text"  # text, number, select, checkbox, textarea, password, color, file_extra, signature_pad
    default: Any = ""
    choices: List[Dict[str, str]] = field(default_factory=list)
    placeholder: str = ""
    help_text: str = ""
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    step: Optional[float] = None
    show_when: Optional[Dict[str, List[str]]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "type": self.type,
            "default": self.default,
            "choices": self.choices,
            "placeholder": self.placeholder,
            "help_text": self.help_text,
            "min": self.min_val,
            "max": self.max_val,
            "step": self.step,
            "show_when": self.show_when,
        }


@dataclass
class ToolResult:
    output_paths: List[Path]
    summary: str = ""
    preview_text: Optional[str] = None
    preview_html: Optional[str] = None
    extra_data: Dict[str, Any] = field(default_factory=dict)


class JobContext:
    """Passed to every tool run for progress updates, cancellation, and subprocess tracking."""

    def __init__(
        self,
        job_id: str,
        work_dir: Path,
        on_progress: Callable[[int, str], None],
        cancel_event: threading.Event,
    ) -> None:
        self.job_id = job_id
        self.work_dir = work_dir
        self._on_progress = on_progress
        self._cancel_event = cancel_event
        self._proc_lock = threading.Lock()
        self._active_procs: List[subprocess.Popen] = []

    def progress(self, percent: int, message: str = "") -> None:
        self.check_cancelled()
        clamped = max(0, min(100, int(percent)))
        self._on_progress(clamped, message)

    def check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise CancellationError("Job was cancelled.")

    def cancel_subprocesses(self) -> None:
        with self._proc_lock:
            for proc in list(self._active_procs):
                try:
                    proc.terminate()
                except OSError:
                    pass
                try:
                    proc.kill()
                except OSError:
                    pass

    def run_subprocess(
        self,
        cmd: List[str],
        cwd: Optional[Path] = None,
        line_callback: Optional[Callable[[str], None]] = None,
    ) -> Tuple[int, str, str]:
        """Run an external CLI command while respecting cancellation."""
        self.check_cancelled()
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        with self._proc_lock:
            self._active_procs.append(proc)
        stdout_lines: List[str] = []
        stderr_lines: List[str] = []

        def _drain(stream, bucket, cb=None):
            if not stream:
                return
            for line in iter(stream.readline, ""):
                bucket.append(line)
                if cb:
                    cb(line)
            stream.close()

        t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_lines, None), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_lines, line_callback), daemon=True)
        t_out.start()
        t_err.start()

        try:
            while proc.poll() is None:
                if self._cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise CancellationError("Job was cancelled.")
                proc.wait(timeout=0.15) if False else threading.Event().wait(0.1)
            t_out.join(timeout=2)
            t_err.join(timeout=2)
            self.check_cancelled()
            return proc.returncode or 0, "".join(stdout_lines), "".join(stderr_lines)
        finally:
            with self._proc_lock:
                if proc in self._active_procs:
                    self._active_procs.remove(proc)


@dataclass
class ToolSpec:
    id: str
    name: str
    group: str  # Convert, Compress, Organize, Edit, Security, Office, Media, Utilities
    description: str
    action_label: str  # Action-oriented button label e.g. "Compress PDF"
    accepted_exts: Tuple[str, ...]  # e.g. (".pdf",) or ("*",) or () for no-file tools (QR, URL)
    min_files: int = 1
    max_files: int = 1  # 0 = unlimited batch
    options: List[ToolOption] = field(default_factory=list)
    required_python: Tuple[str, ...] = ()
    required_binaries: Tuple[str, ...] = ()
    any_binaries: Tuple[str, ...] = ()
    any_python: Tuple[str, ...] = ()
    handler: Optional[Callable[[List[Path], Dict[str, Any], JobContext], ToolResult]] = None
    ui_mode: str = "standard"  # standard, organize_pdf, edit_pdf, sign_pdf, forms_pdf, no_file


def pack_zip(paths: List[Path], zip_path: Path) -> Path:
    """Zip multiple files into a single archive cleanly."""
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        seen: Dict[str, int] = {}
        for p in paths:
            arcname = p.name
            if arcname in seen:
                seen[arcname] += 1
                arcname = f"{p.stem}_{seen[arcname]}{p.suffix}"
            else:
                seen[arcname] = 0
            zf.write(p, arcname=arcname)
    return zip_path


def opt_int(opts: Dict[str, Any], key: str, default: int) -> int:
    """Safely parse integer option without treating 0 as missing."""
    val = opts.get(key, None)
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        raise ToolError(f"Invalid number for '{key}': '{val}'.", "Enter a valid whole number.")


def opt_float(opts: Dict[str, Any], key: str, default: float) -> float:
    """Safely parse float option without treating 0.0 as missing."""
    val = opts.get(key, None)
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        raise ToolError(f"Invalid number for '{key}': '{val}'.", "Enter a valid number.")


def parse_page_selection(spec: str, total_pages: int) -> List[int]:
    """Parse 1-based page spec like '1-3, 5, 8-10' into 0-based indices."""
    if not spec or not spec.strip():
        return list(range(total_pages))
    indices: List[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                pieces = part.split("-", 1)
                start = int(pieces[0].strip()) if pieces[0].strip() else 1
                end = int(pieces[1].strip()) if pieces[1].strip() else total_pages
                if start < 1 or end > total_pages or start > end:
                    raise ToolError(
                        f"Page range '{part}' is out of bounds.",
                        f"Enter page numbers between 1 and {total_pages}.",
                    )
                indices.extend(range(start - 1, end))
            else:
                num = int(part)
                if num < 1 or num > total_pages:
                    raise ToolError(
                        f"Page {num} is out of bounds.",
                        f"Enter page numbers between 1 and {total_pages}.",
                    )
                indices.append(num - 1)
        except ValueError:
            raise ToolError(
                f"Invalid page selection '{part}'.",
                f"Use numbers and ranges like '1-3, 5' (between 1 and {total_pages}).",
            )
    if not indices:
        raise ToolError("No valid pages selected.", f"Enter pages between 1 and {total_pages}.")
    return indices


def human_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}" if value < 10 else f"{value:.1f} {unit}"
        value /= 1024
    return f"{num_bytes} B"
