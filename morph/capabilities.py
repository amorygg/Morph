"""Detect installed Python packages and external CLI binaries on Windows/POSIX."""
from __future__ import annotations

import glob
import importlib.util
import os
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional


# Common Windows fallback paths if user installed tools without adding them to PATH
WINDOWS_BINARY_HINTS: Dict[str, list[str]] = {
    "soffice": [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ],
    "gs": [
        r"C:\Program Files\gs\*\bin\gswin64c.exe",
        r"C:\Program Files (x86)\gs\*\bin\gswin32c.exe",
    ],
    "tesseract": [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ],
    "ffmpeg": [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffmpeg.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffmpeg.exe"),
    ],
    "ffprobe": [
        r"C:\ffmpeg\bin\ffprobe.exe",
        r"C:\Program Files\ffmpeg\bin\ffprobe.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\ffprobe.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffprobe.exe"),
    ],
    "pandoc": [
        r"C:\Program Files\Pandoc\pandoc.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Pandoc\pandoc.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\pandoc.exe"),
    ],
    "exiftool": [
        r"C:\Program Files\ExifTool\exiftool.exe",
        r"C:\exiftool\exiftool.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\exiftool.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\OliverBetz.ExifTool*\*\exiftool.exe"),
    ],
    "oxipng": [
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\oxipng.exe"),
    ],
    "pngquant": [
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\pngquant.exe"),
    ],
    "7z": [
        r"C:\Program Files\7-Zip\7z.exe",
        r"C:\Program Files (x86)\7-Zip\7z.exe",
    ],
}

BINARY_ALIASES: Dict[str, list[str]] = {
    "gs": ["gswin64c", "gswin32c", "gs"],
    "soffice": ["soffice", "libreoffice"],
    "ffmpeg": ["ffmpeg"],
    "ffprobe": ["ffprobe"],
    "tesseract": ["tesseract"],
    "pngquant": ["pngquant"],
    "oxipng": ["oxipng"],
    "pandoc": ["pandoc"],
    "exiftool": ["exiftool"],
    "7z": ["7z", "7zz"],
    "realesrgan": ["realesrgan-ncnn-vulkan"],
}

INSTALL_HINTS: Dict[str, str] = {
    "soffice": "winget install TheDocumentFoundation.LibreOffice",
    "gs": "winget install ArtifexSoftware.Ghostscript",
    "ffmpeg": "winget install Gyan.FFmpeg",
    "ffprobe": "Included with FFmpeg (winget install Gyan.FFmpeg)",
    "tesseract": "winget install UB-Mannheim.TesseractOCR",
    "pngquant": "winget install pngquant.pngquant (or download pngquant binary)",
    "oxipng": "winget install shssoichiro.oxipng",
    "pandoc": "winget install JohnMacFarlane.Pandoc",
    "exiftool": "winget install OliverBetz.ExifTool",
    "7z": "winget install 7zip.7zip",
    "realesrgan": "Download realesrgan-ncnn-vulkan release and add to PATH",
    "pikepdf": "pip install pikepdf",
    "fitz": "pip install PyMuPDF",
    "pymupdf4llm": "pip install pymupdf4llm",
    "img2pdf": "pip install img2pdf",
    "PIL": "pip install Pillow",
    "pillow_heif": "pip install pillow-heif",
    "pptx": "pip install python-pptx",
    "docx": "pip install python-docx",
    "openpyxl": "pip install openpyxl",
    "pdf2docx": "pip install pdf2docx",
    "segno": "pip install segno",
    "cv2": "pip install opencv-python-headless",
    "ocrmypdf": "pip install ocrmypdf",
    "pyhanko": "pip install pyHanko",
    "playwright": "pip install playwright && playwright install chromium",
    "weasyprint": "pip install weasyprint",
    "faster_whisper": "pip install faster-whisper",
    "rembg": "pip install rembg[cpu]",
    "py7zr": "pip install py7zr",
    "pdfplumber": "pip install pdfplumber",
    "watchdog": "pip install watchdog",
}


def find_binary(name: str) -> Optional[str]:
    """Locate an external binary via PATH or common Windows install folders."""
    aliases = BINARY_ALIASES.get(name, [name])
    for alias in aliases:
        found = shutil.which(alias)
        if found:
            return found
    for pattern in WINDOWS_BINARY_HINTS.get(name, []):
        matches = sorted(glob.glob(pattern), reverse=True)
        for m in matches:
            if Path(m).is_file():
                return m
    return None


def has_python_module(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def get_capabilities() -> Dict[str, dict]:
    """Return full status map of Python libraries and external binaries."""
    py_modules = [
        "pikepdf",
        "fitz",
        "pymupdf4llm",
        "img2pdf",
        "PIL",
        "pillow_heif",
        "pptx",
        "docx",
        "openpyxl",
        "pdf2docx",
        "segno",
        "cv2",
        "ocrmypdf",
        "pyhanko",
        "playwright",
        "weasyprint",
        "faster_whisper",
        "rembg",
        "py7zr",
        "pdfplumber",
        "watchdog",
    ]
    binaries = list(BINARY_ALIASES.keys())

    python_status = {
        mod: {
            "available": has_python_module(mod),
            "install": INSTALL_HINTS.get(mod, f"pip install {mod}"),
        }
        for mod in py_modules
    }
    binary_status = {}
    for b in binaries:
        path = find_binary(b)
        binary_status[b] = {
            "available": path is not None,
            "path": path,
            "install": INSTALL_HINTS.get(b, f"Install {b}"),
        }

    return {
        "python": python_status,
        "binaries": binary_status,
    }


def check_requirements(
    required_python: tuple[str, ...] = (),
    required_binaries: tuple[str, ...] = (),
    any_binaries: tuple[str, ...] = (),
    any_python: tuple[str, ...] = (),
) -> tuple[bool, list[str]]:
    """Return (is_ready, missing_items_with_hints)."""
    missing: list[str] = []
    for mod in required_python:
        if not has_python_module(mod):
            missing.append(f"Python package `{mod}` ({INSTALL_HINTS.get(mod, '')})")
    for b in required_binaries:
        if find_binary(b) is None:
            missing.append(f"CLI tool `{b}` ({INSTALL_HINTS.get(b, '')})")
    if any_binaries and not any(find_binary(b) is not None for b in any_binaries):
        joined = " or ".join(f"`{b}`" for b in any_binaries)
        hints = " / ".join(INSTALL_HINTS.get(b, b) for b in any_binaries)
        missing.append(f"CLI tool {joined} ({hints})")
    if any_python and not any(has_python_module(m) for m in any_python):
        joined = " or ".join(f"`{m}`" for m in any_python)
        hints = " / ".join(INSTALL_HINTS.get(m, m) for m in any_python)
        missing.append(f"Python package {joined} ({hints})")
    return len(missing) == 0, missing
