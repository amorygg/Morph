"""Comprehensive instant file inspector for PDF, Image, Office, Video/Audio, Archive, and Text files."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import subprocess
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

from morph.capabilities import find_binary, has_python_module
from morph.tools.base import human_size

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif", ".bmp", ".tiff", ".tif", ".gif", ".ico", ".svg"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".wmv"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".opus", ".wma"}
OFFICE_EXTS = {".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".odp", ".ods"}
TEXT_EXTS = {".txt", ".md", ".markdown", ".html", ".htm", ".json", ".csv", ".xml", ".yaml", ".yml", ".srt", ".vtt", ".epub"}
ARCHIVE_EXTS = {".zip", ".7z", ".tar", ".gz"}

# Standard paper sizes in millimeters (short edge, long edge)
PAPER_SIZES_MM: List[Tuple[str, float, float]] = [
    ("A0", 841.0, 1189.0),
    ("A1", 594.0, 841.0),
    ("A2", 420.0, 594.0),
    ("A3", 297.0, 420.0),
    ("A4", 210.0, 297.0),
    ("A5", 148.0, 210.0),
    ("A6", 105.0, 148.0),
    ("B4", 250.0, 353.0),
    ("B5", 176.0, 250.0),
    ("US Letter", 215.9, 279.4),
    ("US Legal", 215.9, 355.6),
    ("Tabloid", 279.4, 431.8),
    ("F4 / Folio", 210.0, 330.0),
    ("F4 / Folio", 215.9, 330.2),
]


def detect_paper_size(w_mm: float, h_mm: float, tolerance_mm: float = 4.0) -> Tuple[str, str]:
    """Return (paper_name, orientation) for a given width/height in mm."""
    short_e, long_e = (w_mm, h_mm) if w_mm <= h_mm else (h_mm, w_mm)
    if abs(w_mm - h_mm) < 2.0:
        orient = "Square"
    else:
        orient = "Landscape" if w_mm > h_mm else "Portrait"

    best_name = None
    best_err = 999.0
    for name, sw, lh in PAPER_SIZES_MM:
        err = max(abs(short_e - sw), abs(long_e - lh))
        if err <= tolerance_mm and err < best_err:
            best_err = err
            best_name = name

    if best_name:
        return best_name, orient
    return f"Custom ({w_mm:.0f} × {h_mm:.0f} mm)", orient


def detect_category(ext: str) -> str:
    ext = ext.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in OFFICE_EXTS:
        return "office"
    if ext in ARCHIVE_EXTS:
        return "archive"
    if ext in TEXT_EXTS:
        return "document"
    return "other"


def compute_sha256(path: Path, max_bytes: int = 100 * 1024 * 1024) -> str:
    if path.stat().st_size > max_bytes:
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _add_prop(info: Dict[str, Any], label: str, value: Any) -> None:
    if value is None or value == "":
        return
    info["properties"].append({"label": label, "value": str(value)})


def inspect_file(path: Path) -> Dict[str, Any]:
    stat = path.stat()
    ext = path.suffix.lower()
    category = detect_category(ext)
    sha256 = compute_sha256(path) if stat.st_size <= 50 * 1024 * 1024 else ""

    info: Dict[str, Any] = {
        "name": path.name,
        "ext": ext,
        "category": category,
        "size_bytes": stat.st_size,
        "size_human": human_size(stat.st_size),
        "details": [],      # Concise top-line tags
        "properties": [],   # Rich structured key-value pairs for the Inspector grid
        "warnings": [],
        "encrypted": False,
        "has_gps": False,
        "has_exif": False,
        "pages": None,
        "sha256": sha256 or None,
        "sha256_short": sha256[:12] if sha256 else None,
        "meta": {},
    }

    _add_prop(info, "File size", f"{human_size(stat.st_size)} ({stat.st_size:,} bytes)")
    _add_prop(info, "Format", (ext.lstrip(".").upper() or "Unknown") + f" ({category})")

    if category == "pdf":
        _inspect_pdf(path, info)
    elif category == "image":
        _inspect_image(path, info)
    elif category == "office":
        _inspect_office(path, info)
    elif category in ("video", "audio"):
        _inspect_media(path, info)
    elif category == "archive":
        _inspect_archive(path, info)
    elif category == "document":
        _inspect_text(path, info)

    if sha256:
        _add_prop(info, "SHA-256", sha256)

    return info


def _inspect_pdf(path: Path, info: Dict[str, Any]) -> None:
    if has_python_module("fitz"):
        import pymupdf as fitz

        try:
            doc = fitz.open(path)
            if doc.is_encrypted:
                info["encrypted"] = True
                info["warnings"].append("Password-protected PDF")
                info["details"].append("Encrypted")
                _add_prop(info, "Security", "Password-protected (encrypted)")
                doc.close()
                return

            pages = doc.page_count
            info["pages"] = pages
            info["details"].append(f"{pages} page{'s' if pages != 1 else ''}")
            _add_prop(info, "Pages", pages)

            # Inspect page sizes across all pages (up to first 200 pages for speed)
            size_counts: Counter[str] = Counter()
            first_dim_mm = None
            first_dim_in = None
            first_dim_pt = None
            total_images = 0
            seen_xrefs = set()
            total_widgets = 0
            has_text = False

            scan_limit = min(pages, 200)
            for idx in range(scan_limit):
                page = doc[idx]
                r = page.rect
                w_mm = r.width / 72.0 * 25.4
                h_mm = r.height / 72.0 * 25.4
                pname, orient = detect_paper_size(w_mm, h_mm)
                label = f"{pname} ({orient})" if not pname.startswith("Custom") else f"{pname} {orient}"
                size_counts[label] += 1
                if idx == 0:
                    first_dim_mm = f"{w_mm:.1f} × {h_mm:.1f} mm"
                    first_dim_in = f"{r.width / 72.0:.2f} × {r.height / 72.0:.2f} in"
                    first_dim_pt = f"{r.width:.0f} × {r.height:.0f} pt"
                if idx < 40:
                    for im_info in page.get_images(full=False):
                        seen_xrefs.add(im_info[0])
                    total_widgets += len(list(page.widgets() or []))
                    if not has_text and page.get_text("text").strip():
                        has_text = True
            total_images = len(seen_xrefs)

            if size_counts:
                if len(size_counts) == 1:
                    sole_size = next(iter(size_counts.keys()))
                    info["details"].append(sole_size)
                    _add_prop(info, "Paper size", sole_size)
                else:
                    summary_parts = [f"{k} ×{v}" for k, v in size_counts.most_common(4)]
                    info["details"].append(f"Mixed sizes ({size_counts.most_common(1)[0][0]} + more)")
                    _add_prop(info, "Paper sizes", "Mixed: " + ", ".join(summary_parts))

            if first_dim_mm:
                _add_prop(info, "Page 1 dimensions", f"{first_dim_mm}  |  {first_dim_in}  |  {first_dim_pt}")

            meta = doc.metadata or {}
            fmt_ver = meta.get("format") or "PDF"
            _add_prop(info, "PDF version", fmt_ver)
            _add_prop(info, "Searchable text", "Yes" if has_text else "No (likely scanned image)")
            _add_prop(info, "Embedded images", total_images if pages <= 40 else f"{total_images}+ (first 40 pages)")
            toc = doc.get_toc()
            if toc:
                _add_prop(info, "Bookmarks", len(toc))
            if total_widgets:
                _add_prop(info, "Form fields", total_widgets)
                info["details"].append(f"{total_widgets} form fields")

            for field, label in [
                ("title", "Title"),
                ("author", "Author"),
                ("subject", "Subject"),
                ("creator", "Creator app"),
                ("producer", "PDF producer"),
            ]:
                if meta.get(field):
                    _add_prop(info, label, meta[field])
                    info["meta"][label] = meta[field]

            if not has_text and pages > 0:
                info["warnings"].append("No selectable text (run OCR to make searchable)")
            doc.close()
            return
        except Exception:
            pass

    # Fallback via pikepdf
    if has_python_module("pikepdf"):
        import pikepdf

        try:
            with pikepdf.open(path) as pdf:
                pages = len(pdf.pages)
                info["pages"] = pages
                info["details"].append(f"{pages} page{'s' if pages != 1 else ''}")
                _add_prop(info, "Pages", pages)
                if pages > 0:
                    box = pdf.pages[0].MediaBox
                    w_mm = (float(box[2]) - float(box[0])) / 72.0 * 25.4
                    h_mm = (float(box[3]) - float(box[1])) / 72.0 * 25.4
                    pname, orient = detect_paper_size(w_mm, h_mm)
                    info["details"].append(f"{pname} ({orient})")
                    _add_prop(info, "Paper size", f"{pname} ({orient})")
                    _add_prop(info, "Dimensions", f"{w_mm:.1f} × {h_mm:.1f} mm")
                _add_prop(info, "PDF version", f"PDF {pdf.pdf_version}")
        except pikepdf.PasswordError:
            info["encrypted"] = True
            info["warnings"].append("Password-protected PDF")
            info["details"].append("Encrypted")
            _add_prop(info, "Security", "Password-protected")
        except Exception:
            pass


def _inspect_image(path: Path, info: Dict[str, Any]) -> None:
    if path.suffix.lower() == ".svg":
        info["details"].append("SVG vector")
        _add_prop(info, "Type", "Scalable Vector Graphics (SVG)")
        return
    if not has_python_module("PIL"):
        return
    if has_python_module("pillow_heif"):
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
        except Exception:
            pass
    from PIL import ExifTags, Image, ImageOps

    try:
        with Image.open(path) as raw_im:
            im = ImageOps.exif_transpose(raw_im)
            w, h = im.size
            g = math.gcd(w, h) or 1
            ar_w, ar_h = w // g, h // g
            ar_str = f"{ar_w}:{ar_h}" if ar_w <= 32 and ar_h <= 32 else f"{w / max(h, 1):.2f}:1"
            mp = (w * h) / 1_000_000.0
            orient = "Square" if w == h else ("Landscape" if w > h else "Portrait")

            info["details"].append(f"{w} × {h} px")
            info["details"].append(ar_str)
            if raw_im.format:
                info["details"].append(raw_im.format)

            _add_prop(info, "Dimensions", f"{w} × {h} px ({orient})")
            _add_prop(info, "Megapixels", f"{mp:.2f} MP")
            _add_prop(info, "Aspect ratio", ar_str)
            _add_prop(info, "Color mode", f"{im.mode}" + (" (has transparency)" if "A" in im.mode else ""))

            dpi = raw_im.info.get("dpi")
            if dpi and isinstance(dpi, tuple) and dpi[0]:
                dpi_x = int(round(dpi[0]))
                dpi_y = int(round(dpi[1]))
                w_cm = w / dpi_x * 2.54
                h_cm = h / dpi_y * 2.54
                info["details"].append(f"{dpi_x} DPI")
                _add_prop(info, "Resolution (DPI)", f"{dpi_x} × {dpi_y} DPI")
                _add_prop(info, "Print size at DPI", f"{w_cm:.1f} × {h_cm:.1f} cm ({w_cm * 10:.0f} × {h_cm * 10:.0f} mm)")

            n_frames = getattr(raw_im, "n_frames", 1)
            if n_frames > 1:
                _add_prop(info, "Animation frames", n_frames)
                info["details"].append(f"{n_frames} frames")

            exif = raw_im.getexif()
            if exif and len(exif) > 0:
                info["has_exif"] = True
                _add_prop(info, "EXIF tags", f"{len(exif)} tag(s)")
                tag_names = {ExifTags.TAGS.get(k, str(k)): v for k, v in exif.items()}
                cam = " ".join(str(tag_names.get(k, "")).strip() for k in ("Make", "Model") if tag_names.get(k)).strip()
                if cam:
                    _add_prop(info, "Camera", cam)
                if tag_names.get("DateTimeOriginal") or tag_names.get("DateTime"):
                    _add_prop(info, "Date taken", tag_names.get("DateTimeOriginal") or tag_names.get("DateTime"))
                if 34853 in exif:
                    info["has_gps"] = True
                    info["warnings"].append("Contains GPS location metadata")
                    _add_prop(info, "GPS location", "Present (strip metadata before sharing)")
                else:
                    info["warnings"].append("Contains EXIF metadata")
    except Exception:
        pass


def _inspect_office(path: Path, info: Dict[str, Any]) -> None:
    ext = path.suffix.lower()
    if ext == ".pptx" and has_python_module("pptx"):
        try:
            from pptx import Presentation

            prs = Presentation(str(path))
            n = len(prs.slides)
            info["pages"] = n
            info["details"].append(f"{n} slide{'s' if n != 1 else ''}")
            _add_prop(info, "Slides", n)
            w_in = prs.slide_width / 914400.0
            h_in = prs.slide_height / 914400.0
            ratio = w_in / max(h_in, 0.01)
            rlabel = "16:9 Widescreen" if abs(ratio - 16 / 9) < 0.08 else ("4:3 Standard" if abs(ratio - 4 / 3) < 0.08 else f"{ratio:.2f}:1")
            info["details"].append(rlabel)
            _add_prop(info, "Slide size", f"{rlabel} ({w_in * 25.4:.0f} × {h_in * 25.4:.0f} mm)")
            if prs.core_properties.author:
                _add_prop(info, "Author", prs.core_properties.author)
            if prs.core_properties.title:
                _add_prop(info, "Title", prs.core_properties.title)
        except Exception:
            pass
    elif ext == ".docx" and has_python_module("docx"):
        try:
            from docx import Document

            doc = Document(str(path))
            words = sum(len(p.text.split()) for p in doc.paragraphs)
            info["details"].append(f"{len(doc.paragraphs)} paragraphs")
            info["details"].append(f"~{words:,} words")
            _add_prop(info, "Paragraphs", len(doc.paragraphs))
            _add_prop(info, "Words", f"~{words:,}")
            _add_prop(info, "Tables", len(doc.tables))
            if doc.sections:
                sec = doc.sections[0]
                if sec.page_width and sec.page_height:
                    w_mm = sec.page_width.mm
                    h_mm = sec.page_height.mm
                    pname, orient = detect_paper_size(w_mm, h_mm)
                    info["details"].append(f"{pname} ({orient})")
                    _add_prop(info, "Page size", f"{pname} ({orient}) · {w_mm:.0f} × {h_mm:.0f} mm")
            if doc.core_properties.author:
                _add_prop(info, "Author", doc.core_properties.author)
            if doc.core_properties.title:
                _add_prop(info, "Title", doc.core_properties.title)
        except Exception:
            pass
    elif ext == ".xlsx" and has_python_module("openpyxl"):
        try:
            import openpyxl

            wb = openpyxl.load_workbook(str(path), read_only=True)
            names = wb.sheetnames
            info["details"].append(f"{len(names)} sheet{'s' if len(names) != 1 else ''}")
            _add_prop(info, "Sheets", f"{len(names)} ({', '.join(names[:6])}{'...' if len(names) > 6 else ''})")
            wb.close()
        except Exception:
            pass

    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as zf:
                media = [i for i in zf.infolist() if "/media/" in i.filename and not i.is_dir()]
                if media:
                    total_m = sum(i.file_size for i in media)
                    info["details"].append(f"{len(media)} embedded media")
                    _add_prop(info, "Embedded media", f"{len(media)} file(s), {human_size(total_m)} uncompressed")
        except Exception:
            pass


def _inspect_media(path: Path, info: Dict[str, Any]) -> None:
    ffprobe = find_binary("ffprobe")
    if not ffprobe:
        info["details"].append("Install FFmpeg to inspect codecs/duration")
        _add_prop(info, "Media details", "Install FFmpeg (winget install Gyan.FFmpeg) to inspect codecs, FPS, and duration")
        return
    try:
        res = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode == 0 and res.stdout:
            data = json.loads(res.stdout)
            fmt = data.get("format", {})
            if fmt.get("duration"):
                dur = float(fmt["duration"])
                mins, secs = divmod(int(dur), 60)
                hrs, mins = divmod(mins, 60)
                dur_str = f"{hrs}:{mins:02d}:{secs:02d}" if hrs else f"{mins}:{secs:02d}"
                info["details"].append(dur_str)
                _add_prop(info, "Duration", dur_str)
                info["meta"]["duration"] = dur
            if fmt.get("bit_rate"):
                kbps = int(fmt["bit_rate"]) // 1000
                info["details"].append(f"{kbps} kbps")
                _add_prop(info, "Overall bitrate", f"{kbps} kbps")
            if fmt.get("format_long_name"):
                _add_prop(info, "Container", fmt["format_long_name"])

            subs = 0
            for s in data.get("streams", []):
                ctype = s.get("codec_type")
                if ctype == "video":
                    w, h = s.get("width"), s.get("height")
                    fps_raw = s.get("r_frame_rate", "0/1")
                    try:
                        num, den = fps_raw.split("/")
                        fps = f"{float(num) / max(float(den), 1):.2f} fps"
                    except Exception:
                        fps = ""
                    info["details"].append(f"{w}×{h} {s.get('codec_name', '')}")
                    _add_prop(info, "Video", f"{w} × {h} px · {s.get('codec_name', '').upper()} {fps}".strip())
                elif ctype == "audio":
                    sr = f"{int(s['sample_rate']) / 1000:.1f} kHz" if s.get("sample_rate") else ""
                    ch = {1: "Mono", 2: "Stereo"}.get(s.get("channels"), f"{s.get('channels', '')} ch")
                    info["details"].append(f"Audio: {s.get('codec_name', '')}")
                    _add_prop(info, "Audio", f"{s.get('codec_name', '').upper()} · {sr} · {ch}".strip(" ·"))
                elif ctype == "subtitle":
                    subs += 1
            if subs:
                _add_prop(info, "Subtitle tracks", subs)
    except Exception:
        pass


def _inspect_archive(path: Path, info: Dict[str, Any]) -> None:
    if path.suffix.lower() == ".zip" and zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as zf:
                entries = [i for i in zf.infolist() if not i.is_dir()]
                uncomp = sum(i.file_size for i in entries)
                info["details"].append(f"{len(entries)} file{'s' if len(entries) != 1 else ''}")
                _add_prop(info, "Files inside", len(entries))
                _add_prop(info, "Uncompressed size", human_size(uncomp))
                if entries:
                    sample = ", ".join(Path(i.filename).name for i in entries[:5])
                    if len(entries) > 5:
                        sample += f" (+{len(entries) - 5} more)"
                    _add_prop(info, "Contents", sample)
        except Exception:
            pass


def _inspect_text(path: Path, info: Dict[str, Any]) -> None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        lines = raw.splitlines()
        words = len(raw.split())
        info["details"].append(f"{len(lines):,} lines")
        info["details"].append(f"{words:,} words")
        _add_prop(info, "Lines", f"{len(lines):,}")
        _add_prop(info, "Words", f"{words:,}")
        _add_prop(info, "Characters", f"{len(raw):,}")

        ext = path.suffix.lower()
        if ext == ".json":
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    _add_prop(info, "JSON structure", f"Object ({len(parsed)} top-level keys)")
                elif isinstance(parsed, list):
                    _add_prop(info, "JSON structure", f"Array ({len(parsed)} items)")
            except Exception:
                info["warnings"].append("Invalid JSON syntax")
        elif ext == ".csv":
            rows = list(csv.reader(lines[:200]))
            if rows:
                _add_prop(info, "CSV columns", f"{len(rows[0])} ({', '.join(rows[0][:5])})")
    except Exception:
        pass
