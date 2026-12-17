"""PDF Edit & Improve tools: page numbers, watermark, crop, visual annotate, forms, OCR."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import find_binary, has_python_module
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec, opt_float, opt_int


def _open_fitz(path: Path, password: str = ""):
    import pymupdf as fitz

    doc = fitz.open(path)
    if doc.is_encrypted:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ToolError("This PDF has a password.", "Enter the password to continue.", code="password_required")
    return doc


def _hex_to_rgb01(hex_color: str) -> tuple[float, float, float]:
    h = (hex_color or "#1C2738").lstrip("#")
    if len(h) != 6:
        return (0.11, 0.15, 0.22)
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def handle_pdf_page_numbers(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    position = str(opts.get("position", "bottom-right"))
    fmt = str(opts.get("format", "{n} / {total}")) or "{n}"
    start_num = opt_int(opts, "start_num", 1)
    font_size = opt_float(opts, "font_size", 10.0)
    margin = max(0.0, opt_float(opts, "margin", 24.0))
    color = _hex_to_rgb01(str(opts.get("color", "#55657A")))

    doc = _open_fitz(src, password)
    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Numbering page {i + 1}/{total}...")
            page = doc[i]
            rect = page.rect
            label = fmt.replace("{n}", str(start_num + i)).replace("{total}", str(total + start_num - 1))
            y = rect.height - margin if position.startswith("bottom") else margin + font_size
            if position.endswith("left"):
                box = fitz.Rect(margin, y - font_size * 1.4, rect.width - margin, y + 6)
                align = fitz.TEXT_ALIGN_LEFT
            elif position.endswith("center"):
                box = fitz.Rect(margin, y - font_size * 1.4, rect.width - margin, y + 6)
                align = fitz.TEXT_ALIGN_CENTER
            else:
                box = fitz.Rect(margin, y - font_size * 1.4, rect.width - margin, y + 6)
                align = fitz.TEXT_ALIGN_RIGHT
            page.insert_textbox(box, label, fontsize=font_size, color=color, align=align)
        out = ctx.work_dir / f"{src.stem}_numbered.pdf"
        doc.save(out, garbage=3, deflate=True)
    finally:
        doc.close()
    return ToolResult(output_paths=[out], summary=f"Added page numbers to {total} page(s).")


def handle_pdf_watermark(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    text = str(opts.get("text", "CONFIDENTIAL")).strip()
    font_size = opt_float(opts, "font_size", 44.0)
    opacity = max(0.05, min(1.0, opt_float(opts, "opacity", 0.25)))
    angle = opt_float(opts, "angle", 45.0)
    color = _hex_to_rgb01(str(opts.get("color", "#55657A")))
    image_b64 = str(opts.get("watermark_image_b64", "")).strip()

    if not text and not image_b64:
        raise ToolError("Enter watermark text or pick an image.", "Provide text such as DRAFT or CONFIDENTIAL.")

    doc = _open_fitz(src, password)
    try:
        total = doc.page_count
        img_bytes = None
        if image_b64:
            if "," in image_b64:
                image_b64 = image_b64.split(",", 1)[1]
            img_bytes = base64.b64decode(image_b64)

        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Watermarking page {i + 1}/{total}...")
            page = doc[i]
            rect = page.rect
            if img_bytes:
                w = rect.width * 0.45
                h = rect.height * 0.25
                box = fitz.Rect((rect.width - w) / 2, (rect.height - h) / 2, (rect.width + w) / 2, (rect.height + h) / 2)
                page.insert_image(box, stream=img_bytes, overlay=True)
            else:
                tw = fitz.get_text_length(text, fontname="helv", fontsize=font_size)
                center = fitz.Point(rect.width / 2, rect.height / 2)
                origin = fitz.Point(center.x - tw / 2, center.y + font_size / 3)
                morph = (center, fitz.Matrix(-angle))
                page.insert_text(
                    origin,
                    text,
                    fontname="helv",
                    fontsize=font_size,
                    color=color,
                    fill_opacity=opacity,
                    morph=morph,
                    overlay=True,
                )
        out = ctx.work_dir / f"{src.stem}_watermarked.pdf"
        doc.save(out, garbage=3, deflate=True)
    finally:
        doc.close()
    return ToolResult(output_paths=[out], summary=f"Stamped watermark across {total} page(s).")


def handle_pdf_crop(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    top = max(0.0, opt_float(opts, "top", 0.0))
    right = max(0.0, opt_float(opts, "right", 0.0))
    bottom = max(0.0, opt_float(opts, "bottom", 0.0))
    left = max(0.0, opt_float(opts, "left", 0.0))
    unit = str(opts.get("unit", "mm"))
    scale = 72.0 / 25.4 if unit == "mm" else 1.0

    doc = _open_fitz(src, password)
    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Cropping page {i + 1}/{total}...")
            page = doc[i]
            r = page.rect
            vis_nr = fitz.Rect(
                r.x0 + left * scale,
                r.y0 + top * scale,
                r.x1 - right * scale,
                r.y1 - bottom * scale,
            )
            if vis_nr.width <= 10 or vis_nr.height <= 10:
                raise ToolError("Crop margins are larger than the page.", "Reduce the margin values.")
            # Transform displayed (possibly rotated) coordinates back to unrotated MediaBox coordinates
            nr = (vis_nr * page.derotation_matrix).normalize() & page.mediabox
            if nr.is_empty or nr.width <= 10 or nr.height <= 10:
                raise ToolError("Crop margins are larger than the page.", "Reduce the margin values.")
            page.set_cropbox(nr)
        out = ctx.work_dir / f"{src.stem}_cropped.pdf"
        doc.save(out, garbage=3, deflate=True)
    finally:
        doc.close()
    return ToolResult(output_paths=[out], summary=f"Cropped margins on {total} page(s).")


def handle_pdf_edit(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Apply visual text, rectangle/highlight, and image annotations placed via the UI canvas."""
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    raw_items = opts.get("annotations", "[]")
    items = json.loads(raw_items) if isinstance(raw_items, str) else (raw_items or [])
    if not items:
        raise ToolError("No edits placed yet.", "Click on the PDF preview to add text or shapes before saving.")

    doc = _open_fitz(src, password)
    try:
        for idx, item in enumerate(items):
            pno = int(item.get("page", 1)) - 1
            if pno < 0 or pno >= doc.page_count:
                continue
            page = doc[pno]
            r = page.rect
            # Coordinates are normalized [0..1] relative to page width/height
            x = float(item.get("x", 0.1)) * r.width
            y = float(item.get("y", 0.1)) * r.height
            kind = item.get("kind", "text")
            color = _hex_to_rgb01(str(item.get("color", "#1C2738")))

            if kind == "text":
                text = str(item.get("text", "")).strip()
                fsize = float(item.get("font_size", 14) or 14)
                if text:
                    page.insert_text(fitz.Point(x, y), text, fontsize=fsize, color=color)
            elif kind == "rect":
                w = float(item.get("w", 0.2)) * r.width
                h = float(item.get("h", 0.06)) * r.height
                fill = bool(item.get("fill", False))
                shape = page.new_shape()
                shape.draw_rect(fitz.Rect(x, y, x + w, y + h))
                shape.finish(
                    color=color,
                    fill=color if fill else None,
                    fill_opacity=0.25 if fill else 1.0,
                    width=1.5,
                )
                shape.commit()
            elif kind == "image" and item.get("image_b64"):
                b64 = item["image_b64"].split(",", 1)[-1]
                w = float(item.get("w", 0.25)) * r.width
                h = float(item.get("h", 0.12)) * r.height
                page.insert_image(fitz.Rect(x, y, x + w, y + h), stream=base64.b64decode(b64))
            ctx.progress(int(((idx + 1) / len(items)) * 90), f"Applying edit {idx + 1}/{len(items)}...")

        out = ctx.work_dir / f"{src.stem}_edited.pdf"
        doc.save(out, garbage=3, deflate=True)
    finally:
        doc.close()
    return ToolResult(output_paths=[out], summary=f"Applied {len(items)} edit(s) to PDF.")


def handle_pdf_forms(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Fill existing AcroForm fields in a PDF and optionally flatten them."""
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    fields_raw = opts.get("field_values", "{}")
    values = json.loads(fields_raw) if isinstance(fields_raw, str) and fields_raw.strip() else (fields_raw or {})
    flatten = bool(opts.get("flatten", False))

    doc = _open_fitz(src, password)
    filled = 0
    try:
        for page in doc:
            for widget in page.widgets() or []:
                name = widget.field_name
                if name in values:
                    val = values[name]
                    if widget.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                        widget.field_value = bool(val)
                    else:
                        widget.field_value = str(val)
                    widget.update()
                    filled += 1
        if flatten and hasattr(doc, "bake"):
            doc.bake(widgets=True)
        out = ctx.work_dir / f"{src.stem}_filled.pdf"
        doc.save(out, garbage=3, deflate=True)
    finally:
        doc.close()
    return ToolResult(output_paths=[out], summary=f"Updated {filled} form field(s).")


def handle_pdf_ocr(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    src = files[0]
    lang = str(opts.get("language", "eng+ind")).strip() or "eng"
    deskew = bool(opts.get("deskew", True))
    force = bool(opts.get("force_ocr", False))
    out = ctx.work_dir / f"{src.stem}_ocr.pdf"

    if not has_python_module("ocrmypdf") or not find_binary("tesseract"):
        raise ToolError(
            "OCR PDF requires OCRmyPDF and Tesseract.",
            "Install Tesseract (winget install UB-Mannheim.TesseractOCR) and run: pip install ocrmypdf",
        )

    import sys

    cmd = [sys.executable, "-m", "ocrmypdf", "-l", lang, "--optimize", "1"]
    if deskew:
        cmd.append("--deskew")
    if force:
        cmd.append("--force-ocr")
    else:
        cmd.append("--skip-text")
    cmd.extend([str(src), str(out)])

    ctx.progress(20, f"Running OCR ({lang})...")
    code, _, err = ctx.run_subprocess(cmd)
    if code != 0 or not out.exists():
        raise ToolError("OCR failed.", err[-350:] or "Verify the language pack is installed in Tesseract.")
    return ToolResult(output_paths=[out], summary=f"Created searchable PDF (OCR language: {lang}).")


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="pdf_page_numbers",
        name="Add page numbers",
        group="Edit",
        description="Stamp clean page numbers onto every page.",
        action_label="Add page numbers",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "position",
                "Position",
                "select",
                default="bottom-right",
                choices=[
                    {"value": "bottom-right", "label": "Bottom right"},
                    {"value": "bottom-center", "label": "Bottom center"},
                    {"value": "bottom-left", "label": "Bottom left"},
                    {"value": "top-right", "label": "Top right"},
                    {"value": "top-center", "label": "Top center"},
                    {"value": "top-left", "label": "Top left"},
                ],
            ),
            ToolOption("format", "Format", "text", default="{n} / {total}", help_text="Use {n} and {total}"),
            ToolOption("start_num", "Start number", "number", default=1, min_val=0, max_val=9999),
            ToolOption("font_size", "Font size (pt)", "number", default=10, min_val=6, max_val=36),
            ToolOption("color", "Text color", "color", default="#55657A"),
        ],
        required_python=("fitz",),
        handler=handle_pdf_page_numbers,
    ),
    ToolSpec(
        id="pdf_watermark",
        name="Add watermark",
        group="Edit",
        description="Stamp diagonal text across every page of a PDF.",
        action_label="Add watermark",
        accepted_exts=(".pdf",),
        options=[
            ToolOption("text", "Watermark text", "text", default="CONFIDENTIAL"),
            ToolOption("font_size", "Font size", "number", default=44, min_val=12, max_val=120),
            ToolOption("opacity", "Opacity (0.05 – 1.0)", "number", default=0.22, min_val=0.05, max_val=1.0, step=0.05),
            ToolOption("angle", "Angle (degrees)", "number", default=45, min_val=-90, max_val=90),
            ToolOption("color", "Color", "color", default="#55657A"),
        ],
        required_python=("fitz",),
        handler=handle_pdf_watermark,
    ),
    ToolSpec(
        id="pdf_crop",
        name="Crop PDF margins",
        group="Edit",
        description="Trim uniform margins from top, right, bottom, or left of all pages.",
        action_label="Crop PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption("unit", "Unit", "select", default="mm", choices=[{"value": "mm", "label": "Millimeters (mm)"}, {"value": "pt", "label": "Points (pt)"}]),
            ToolOption("top", "Top", "number", default=10, min_val=0, max_val=200),
            ToolOption("right", "Right", "number", default=10, min_val=0, max_val=200),
            ToolOption("bottom", "Bottom", "number", default=10, min_val=0, max_val=200),
            ToolOption("left", "Left", "number", default=10, min_val=0, max_val=200),
        ],
        required_python=("fitz",),
        handler=handle_pdf_crop,
    ),
    ToolSpec(
        id="pdf_edit",
        name="Edit / Annotate PDF",
        group="Edit",
        description="Click on PDF pages to place text, highlight boxes, or stamps visually.",
        action_label="Save edited PDF",
        accepted_exts=(".pdf",),
        ui_mode="edit_pdf",
        options=[],
        required_python=("fitz",),
        handler=handle_pdf_edit,
    ),
    ToolSpec(
        id="pdf_forms",
        name="Fill PDF forms",
        group="Edit",
        description="Inspect and fill interactive form fields in a PDF.",
        action_label="Save filled form",
        accepted_exts=(".pdf",),
        ui_mode="forms_pdf",
        options=[ToolOption("flatten", "Flatten fields after filling", "checkbox", default=False)],
        required_python=("fitz",),
        handler=handle_pdf_forms,
    ),
    ToolSpec(
        id="pdf_ocr",
        name="OCR PDF (searchable)",
        group="Edit",
        description="Add a searchable text layer to scanned PDFs (supports English & Indonesian).",
        action_label="Run OCR",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "language",
                "OCR language",
                "select",
                default="eng+ind",
                choices=[
                    {"value": "eng+ind", "label": "English + Indonesian"},
                    {"value": "ind", "label": "Indonesian (ind)"},
                    {"value": "eng", "label": "English (eng)"},
                ],
            ),
            ToolOption("deskew", "Deskew crooked scans", "checkbox", default=True),
            ToolOption("force_ocr", "Force re-OCR even if text exists", "checkbox", default=False),
        ],
        required_python=("ocrmypdf",),
        required_binaries=("tesseract",),
        handler=handle_pdf_ocr,
    ),
]
