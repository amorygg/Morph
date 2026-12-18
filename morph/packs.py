"""Modular feature packs so users only install the libraries and CLI tools they actually use."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from morph.capabilities import find_binary, has_python_module


@dataclass(frozen=True)
class FeaturePack:
    id: str
    name: str
    category: str  # "Python Pack" or "System CLI" or "Optional Extra"
    description: str
    size_hint: str
    pip_packages: Tuple[str, ...] = ()
    check_modules: Tuple[str, ...] = ()
    check_binaries: Tuple[str, ...] = ()
    winget_id: Optional[str] = None
    brew_pkg: Optional[str] = None
    apt_pkg: Optional[str] = None
    post_pip_cmd: Tuple[str, ...] = ()
    default_selected: bool = False
    required: bool = False


FEATURE_PACKS: List[FeaturePack] = [
    FeaturePack(
        id="core",
        name="Core App (Required)",
        category="Python Pack",
        description="Web UI, ZIP/Unzip, Batch Rename, File Checksum, Recipes, and basic File Inspector.",
        size_hint="~15 MB",
        pip_packages=("fastapi>=0.115.0", "uvicorn[standard]>=0.30.0", "jinja2>=3.1.4", "python-multipart>=0.0.9"),
        check_modules=("fastapi", "uvicorn", "jinja2", "multipart"),
        default_selected=True,
        required=True,
    ),
    FeaturePack(
        id="pdf",
        name="PDF Core Suite",
        category="Python Pack",
        description="Merge, Split, Organize, Compress, Rotate, Watermark, Page Numbers, Sign, Redact, Protect/Unlock, Flatten, Grayscale, N-up, Normalize, Forms, Edit, Compare, Markdown, Excel.",
        size_hint="~60 MB",
        pip_packages=("pikepdf>=9.0.0", "PyMuPDF>=1.24.0", "pymupdf4llm>=0.0.17", "img2pdf>=0.5.1", "Pillow>=10.4.0", "openpyxl>=3.1.5"),
        check_modules=("pikepdf", "fitz", "pymupdf4llm", "img2pdf", "PIL", "openpyxl"),
        default_selected=True,
    ),
    FeaturePack(
        id="images",
        name="Image & Photo Tools",
        category="Python Pack",
        description="Convert JPG/PNG/WebP/HEIC/AVIF, Compress, Resize & ID Presets, ID/KTP Safe Watermark, Stitch, Collage, Favicon Pack, Metadata Scrubber.",
        size_hint="~20 MB",
        pip_packages=("Pillow>=10.4.0", "pillow-heif>=0.18.0"),
        check_modules=("PIL", "pillow_heif"),
        default_selected=True,
    ),
    FeaturePack(
        id="office",
        name="Office & Data Tools",
        category="Python Pack",
        description="Compress PPTX/DOCX/XLSX, Images to PowerPoint, Extract Office Text, Document Diff, and XLSX/CSV/JSON Data Converter.",
        size_hint="~10 MB",
        pip_packages=("python-pptx>=1.0.2", "python-docx>=1.1.2", "openpyxl>=3.1.5", "Pillow>=10.4.0"),
        check_modules=("pptx", "docx", "openpyxl", "PIL"),
        default_selected=True,
    ),
    FeaturePack(
        id="pdf_word",
        name="PDF to Word (.docx)",
        category="Python Pack",
        description="Convert digital PDFs into editable Microsoft Word documents.",
        size_hint="~15 MB",
        pip_packages=("pdf2docx>=0.5.8",),
        check_modules=("pdf2docx",),
    ),
    FeaturePack(
        id="pdf_scan",
        name="Scan Phone Photos to PDF",
        category="Python Pack",
        description="OpenCV paper edge detection, perspective straightening, and shadow cleanup.",
        size_hint="~50 MB",
        pip_packages=("opencv-python-headless>=4.10.0", "img2pdf>=0.5.1", "Pillow>=10.4.0"),
        check_modules=("cv2", "img2pdf"),
    ),
    FeaturePack(
        id="utilities",
        name="QR Codes & Watch Folder",
        category="Python Pack",
        description="Generate PNG/SVG/Wi-Fi QR codes and auto-process files dropped in a Watch Folder.",
        size_hint="~2 MB",
        pip_packages=("segno>=1.6.1", "watchdog>=4.0.0"),
        check_modules=("segno", "watchdog"),
        default_selected=True,
    ),
    # System CLI tools (only download what you actually want!)
    FeaturePack(
        id="ffmpeg",
        name="Video & Audio Suite (FFmpeg)",
        category="System CLI",
        description="MP4 to MP3, Video/Audio Converter, Compress Video (8/25/50 MB), Video to GIF, Trim/Merge, Subtitles, Loudness Normalize, Frame Grabber.",
        size_hint="~110 MB",
        check_binaries=("ffmpeg",),
        winget_id="Gyan.FFmpeg",
        brew_pkg="ffmpeg",
        apt_pkg="ffmpeg",
    ),
    FeaturePack(
        id="libreoffice",
        name="Office to PDF & Slides (LibreOffice)",
        category="System CLI",
        description="Convert Word/PowerPoint/Excel to PDF, PowerPoint to Images, and Slides to Video.",
        size_hint="~340 MB",
        check_binaries=("soffice",),
        winget_id="TheDocumentFoundation.LibreOffice",
        brew_pkg="--cask libreoffice",
        apt_pkg="libreoffice",
    ),
    FeaturePack(
        id="ghostscript",
        name="Archival PDF/A & Extra Compression (Ghostscript)",
        category="System CLI",
        description="ISO PDF/A-2b export and Ghostscript-powered PDF compression.",
        size_hint="~45 MB",
        check_binaries=("gs",),
        winget_id="ArtifexSoftware.Ghostscript",
        brew_pkg="ghostscript",
        apt_pkg="ghostscript",
    ),
    FeaturePack(
        id="ocr",
        name="OCR Searchable PDFs (OCRmyPDF + Tesseract)",
        category="System CLI",
        description="Add a searchable text layer to scanned PDFs (English, Indonesian, etc.).",
        size_hint="~85 MB",
        pip_packages=("ocrmypdf>=16.4.0",),
        check_modules=("ocrmypdf",),
        check_binaries=("tesseract",),
        winget_id="UB-Mannheim.TesseractOCR",
        brew_pkg="tesseract",
        apt_pkg="tesseract-ocr",
    ),
    FeaturePack(
        id="pandoc",
        name="Document Converter (Pandoc)",
        category="System CLI",
        description="Convert between Word (.docx), Markdown, HTML, and EPUB.",
        size_hint="~40 MB",
        check_binaries=("pandoc",),
        winget_id="JohnMacFarlane.Pandoc",
        brew_pkg="pandoc",
        apt_pkg="pandoc",
    ),
    FeaturePack(
        id="exiftool",
        name="Deep Metadata Scrubber (ExifTool)",
        category="System CLI",
        description="Strip metadata from video, audio, PDFs, and raw camera formats.",
        size_hint="~12 MB",
        check_binaries=("exiftool",),
        winget_id="OliverBetz.ExifTool",
        brew_pkg="exiftool",
        apt_pkg="libimage-exiftool-perl",
    ),
    # Optional heavy extras
    FeaturePack(
        id="html_pdf",
        name="Live Web Page to PDF (Playwright)",
        category="Optional Extra",
        description="Capture live URLs and web pages as A4 PDFs using headless Chromium.",
        size_hint="~180 MB",
        pip_packages=("playwright>=1.46.0",),
        check_modules=("playwright",),
        post_pip_cmd=("playwright", "install", "chromium"),
    ),
    FeaturePack(
        id="rembg",
        name="Remove Image Background (rembg)",
        category="Optional Extra",
        description="Cut out photo subjects onto transparent PNGs locally via ONNX.",
        size_hint="~220 MB",
        pip_packages=("rembg[cpu]>=2.0.59",),
        check_modules=("rembg",),
    ),
    FeaturePack(
        id="whisper",
        name="Speech to Text (faster-whisper)",
        category="Optional Extra",
        description="Transcribe audio/video into text or .srt subtitles locally on CPU.",
        size_hint="~180 MB",
        pip_packages=("faster-whisper>=1.0.3",),
        check_modules=("faster_whisper",),
    ),
]

PACKS_BY_ID: Dict[str, FeaturePack] = {p.id: p for p in FEATURE_PACKS}


def is_pack_installed(pack: FeaturePack) -> bool:
    mods_ok = all(has_python_module(m) for m in pack.check_modules)
    bins_ok = all(find_binary(b) is not None for b in pack.check_binaries)
    return mods_ok and bins_ok


def pack_manual_command(pack: FeaturePack) -> str:
    parts: List[str] = []
    if pack.pip_packages:
        parts.append("pip install " + " ".join(pack.pip_packages))
    if pack.post_pip_cmd:
        parts.append(" ".join(pack.post_pip_cmd))
    if pack.winget_id:
        parts.append(f"winget install --id {pack.winget_id} --exact")
    return " && ".join(parts)


def list_packs_status() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for p in FEATURE_PACKS:
        rows.append(
            {
                "id": p.id,
                "name": p.name,
                "category": p.category,
                "description": p.description,
                "size_hint": p.size_hint,
                "installed": is_pack_installed(p),
                "required": p.required,
                "default_selected": p.default_selected,
                "manual_cmd": pack_manual_command(p),
            }
        )
    return rows


def install_packs(
    pack_ids: List[str],
    python_exe: Optional[str] = None,
    progress_cb=None,
    ctx=None,
) -> Tuple[List[str], List[str]]:
    """Install only the whitelisted feature packs requested by the user.

    Returns (installed_pack_ids, error_messages).
    """
    py = python_exe or sys.executable
    selected: List[FeaturePack] = []
    for pid in pack_ids:
        pack = PACKS_BY_ID.get(pid)
        if pack and pack not in selected:
            selected.append(pack)
    if not selected:
        return [], ["No valid packs selected."]

    def _run(cmd: List[str]) -> Tuple[int, str, str]:
        if ctx is not None:
            return ctx.run_subprocess(cmd)
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return res.returncode, res.stdout, res.stderr

    def _report(pct: int, msg: str) -> None:
        if ctx is not None:
            ctx.progress(pct, msg)
        elif progress_cb:
            progress_cb(pct, msg)

    succeeded: List[str] = []
    errors: List[str] = []

    # 1. Batch all pip packages from selected packs into one fast pip call
    pip_pkgs: List[str] = []
    for p in selected:
        for pkg in p.pip_packages:
            if pkg not in pip_pkgs:
                pip_pkgs.append(pkg)

    total_steps = (1 if pip_pkgs else 0) + sum(1 for p in selected if p.post_pip_cmd) + sum(1 for p in selected if p.winget_id)
    step_done = 0

    if pip_pkgs:
        _report(10, f"Installing {len(pip_pkgs)} Python package(s)...")
        code, _, err = _run([py, "-m", "pip", "install", *pip_pkgs])
        step_done += 1
        if code != 0:
            errors.append(f"pip install failed: {err.strip()[-250:]}")

    # 2. Run any post-pip steps (e.g., playwright install chromium)
    for p in selected:
        if p.post_pip_cmd:
            pct = 15 + int((step_done / max(total_steps, 1)) * 75)
            _report(pct, f"Finishing setup for {p.name}...")
            cmd = [py, "-m", *p.post_pip_cmd]
            code, _, err = _run(cmd)
            step_done += 1
            if code != 0:
                errors.append(f"{p.name} post-install failed: {err.strip()[-200:]}")

    # 3. Install selected CLI binaries via winget (Windows) / brew (macOS)
    for p in selected:
        if not p.winget_id and not p.brew_pkg:
            continue
        if p.check_binaries and all(find_binary(b) is not None for b in p.check_binaries):
            step_done += 1
            continue
        pct = 15 + int((step_done / max(total_steps, 1)) * 75)
        _report(pct, f"Installing {p.name}...")
        if os.name == "nt" and p.winget_id:
            winget = shutil.which("winget")
            if not winget:
                errors.append(f"{p.name}: winget is not available. Install manually: {p.winget_id}")
            else:
                code, _, err = _run(
                    [
                        winget,
                        "install",
                        "--id",
                        p.winget_id,
                        "--exact",
                        "--accept-source-agreements",
                        "--accept-package-agreements",
                    ]
                )
                if code != 0:
                    errors.append(f"{p.name} winget install returned code {code}: {err.strip()[-200:]}")
        elif sys.platform == "darwin" and p.brew_pkg:
            brew = shutil.which("brew")
            if brew:
                code, _, err = _run([brew, "install", *p.brew_pkg.split()])
                if code != 0:
                    errors.append(f"{p.name} brew install failed: {err.strip()[-200:]}")
            else:
                errors.append(f"{p.name}: install Homebrew or run `brew install {p.brew_pkg}`.")
        elif p.apt_pkg:
            errors.append(f"{p.name}: install with `sudo apt install {p.apt_pkg}`.")
        step_done += 1

    for p in selected:
        if is_pack_installed(p):
            succeeded.append(p.id)

    _report(98, "Refreshing installed tool capabilities...")
    return succeeded, errors
