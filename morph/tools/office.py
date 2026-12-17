"""Office, PowerPoint, Pandoc document conversion, and Document Diff tools."""
from __future__ import annotations

import difflib
import html
import io
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import find_binary
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec


def _run_libreoffice_to_pdf(src: Path, out_dir: Path, ctx: JobContext) -> Path:
    soffice = find_binary("soffice")
    if not soffice:
        raise ToolError(
            "LibreOffice is required for Office-to-PDF conversion.",
            "Install LibreOffice: winget install TheDocumentFoundation.LibreOffice",
        )
    # Isolated per-job LibreOffice profile avoids concurrency deadlocks in batch mode
    profile_dir = ctx.work_dir / f"lo_profile_{src.stem}"
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile_uri = profile_dir.resolve().as_uri()
    cmd = [
        soffice,
        "--headless",
        f"-env:UserInstallation={profile_uri}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(src),
    ]
    code, _, err = ctx.run_subprocess(cmd)
    expected = out_dir / f"{src.stem}.pdf"
    if code != 0 or not expected.exists():
        raise ToolError("LibreOffice conversion failed.", err[-300:] or "Check that the file opens in LibreOffice.")
    return expected


def handle_office_to_pdf(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    outputs: List[Path] = []
    for i, f in enumerate(files):
        ctx.progress(int(((i + 0.3) / len(files)) * 90), f"Converting {f.name} to PDF...")
        outputs.append(_run_libreoffice_to_pdf(f, ctx.work_dir, ctx))
    return ToolResult(output_paths=outputs, summary=f"Converted {len(outputs)} Office file(s) to PDF.")


def handle_pptx_to_images(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz

    src = files[0]
    fmt = str(opts.get("format", "png")).lower()
    dpi = int(opts.get("dpi", 150) or 150)
    ctx.progress(20, "Rendering PowerPoint slides via LibreOffice...")
    pdf_path = _run_libreoffice_to_pdf(src, ctx.work_dir, ctx)

    doc = fitz.open(pdf_path)
    outputs: List[Path] = []
    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(40 + int(((i + 1) / max(total, 1)) * 55), f"Exporting slide {i + 1}/{total}...")
            pix = doc[i].get_pixmap(dpi=dpi)
            ext = "jpg" if fmt in ("jpg", "jpeg") else "png"
            out = ctx.work_dir / f"{src.stem}_slide{i + 1:03d}.{ext}"
            if ext == "jpg":
                pix.save(str(out), output="jpeg", jpg_quality=92)
            else:
                pix.save(str(out))
            outputs.append(out)
    finally:
        doc.close()
    return ToolResult(output_paths=outputs, summary=f"Exported {len(outputs)} slide image(s).")


def handle_images_to_pptx(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    from PIL import Image, ImageOps
    from pptx import Presentation
    from pptx.util import Inches

    aspect = str(opts.get("aspect", "16:9"))
    prs = Presentation()
    if aspect == "4:3":
        prs.slide_width = Inches(10)
        prs.slide_height = Inches(7.5)
    else:
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    sw = prs.slide_width
    sh = prs.slide_height
    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Adding slide {i + 1}/{len(files)}...")
        with Image.open(f) as im:
            im = ImageOps.exif_transpose(im)
            iw, ih = im.size
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="PNG")
            buf.seek(0)
        slide = prs.slides.add_slide(blank)
        slide_ratio = sw / sh
        img_ratio = iw / max(ih, 1)
        if img_ratio > slide_ratio:
            pic_w = sw
            pic_h = int(sw / img_ratio)
            left, top = 0, int((sh - pic_h) / 2)
        else:
            pic_h = sh
            pic_w = int(sh * img_ratio)
            left, top = int((sw - pic_w) / 2), 0
        slide.shapes.add_picture(buf, left, top, width=pic_w, height=pic_h)

    out = ctx.work_dir / "slides_from_images.pptx"
    prs.save(str(out))
    return ToolResult(output_paths=[out], summary=f"Built PowerPoint deck with {len(files)} slide(s).")


def handle_slides_to_video(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz

    ffmpeg = find_binary("ffmpeg")
    if not ffmpeg:
        raise ToolError("FFmpeg is required to render slides to video.", "Install FFmpeg: winget install Gyan.FFmpeg")

    src = files[0]
    seconds_per_slide = max(1, float(opts.get("seconds_per_slide", 4) or 4))
    ctx.progress(15, "Rendering slides to PDF...")
    pdf_path = _run_libreoffice_to_pdf(src, ctx.work_dir, ctx)

    frames_dir = ctx.work_dir / "frames"
    frames_dir.mkdir(exist_ok=True)
    doc = fitz.open(pdf_path)
    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(25 + int(((i + 1) / max(total, 1)) * 35), f"Exporting slide {i + 1}/{total}...")
            pix = doc[i].get_pixmap(dpi=150)
            pix.save(str(frames_dir / f"slide_{i + 1:04d}.png"))
    finally:
        doc.close()

    out = ctx.work_dir / f"{src.stem}_slideshow.mp4"
    fps_in = 1.0 / seconds_per_slide
    ctx.progress(70, "Encoding slideshow MP4 via FFmpeg...")
    cmd = [
        ffmpeg,
        "-y",
        "-framerate",
        f"{fps_in:.4f}",
        "-i",
        str(frames_dir / "slide_%04d.png"),
        "-vf",
        "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v",
        "libx264",
        "-r",
        "24",
        "-pix_fmt",
        "yuv420p",
        str(out),
    ]
    code, _, err = ctx.run_subprocess(cmd)
    if code != 0 or not out.exists():
        raise ToolError("FFmpeg slideshow encoding failed.", err[-300:])
    return ToolResult(output_paths=[out], summary=f"Rendered {total} slides to MP4 ({seconds_per_slide:g}s/slide).")


def handle_compress_office(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Compress embedded images inside .pptx, .docx, or .xlsx while preserving extensions & XML."""
    from PIL import Image

    src = files[0]
    quality = max(25, min(95, int(opts.get("quality", 72) or 72)))
    max_dim = int(opts.get("max_dim", 1600) or 1600)
    pngquant = find_binary("pngquant")

    if not zipfile.is_zipfile(src):
        raise ToolError("This file is not a valid modern Office archive (.docx/.pptx/.xlsx).")

    out = ctx.work_dir / f"{src.stem}_compressed{src.suffix}"
    recompressed = 0

    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        infos = zin.infolist()
        for idx, info in enumerate(infos):
            ctx.progress(int(((idx + 1) / max(len(infos), 1)) * 92), f"Processing {Path(info.filename).name}...")
            data = zin.read(info.filename)
            lower = info.filename.lower()
            is_media = "/media/" in lower and lower.endswith((".jpg", ".jpeg", ".png"))
            if is_media and len(data) > 8000:
                try:
                    im = Image.open(io.BytesIO(data))
                    if max_dim and max(im.size) > max_dim:
                        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    if lower.endswith((".jpg", ".jpeg")):
                        im.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
                        cand = buf.getvalue()
                    else:
                        # Keep PNG extension intact so [Content_Types].xml & .rels stay 100% valid
                        im.save(buf, format="PNG", optimize=True)
                        cand = buf.getvalue()
                        if pngquant:
                            tmp_in = ctx.work_dir / f"_mq_{idx}.png"
                            tmp_out = ctx.work_dir / f"_mq_{idx}_q.png"
                            tmp_in.write_bytes(cand)
                            code, _, _ = ctx.run_subprocess(
                                [pngquant, "--force", "--quality=60-85", "--output", str(tmp_out), str(tmp_in)]
                            )
                            if code == 0 and tmp_out.exists():
                                cand = tmp_out.read_bytes()
                            tmp_in.unlink(missing_ok=True)
                            tmp_out.unlink(missing_ok=True)
                    if len(cand) < len(data):
                        data = cand
                        recompressed += 1
                except Exception:
                    pass
            zout.writestr(info, data)

    return ToolResult(output_paths=[out], summary=f"Optimized {recompressed} embedded image(s) inside {src.suffix}.")


def handle_office_extract_text(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    src = files[0]
    ext = src.suffix.lower()
    lines: List[str] = []

    if ext == ".pptx":
        from pptx import Presentation

        prs = Presentation(str(src))
        for i, slide in enumerate(prs.slides, 1):
            lines.append(f"## Slide {i}")
            for shape in slide.shapes:
                if shape.has_text_frame:
                    t = shape.text_frame.text.strip()
                    if t:
                        lines.append(t)
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    lines.append(f"> Notes: {notes}")
            lines.append("")
    elif ext == ".docx":
        from docx import Document

        doc = Document(str(src))
        for p in doc.paragraphs:
            if p.text.strip():
                lines.append(p.text)
    else:
        raise ToolError("Drop a .pptx or .docx file to extract text.")

    content = "\n".join(lines).strip()
    out = ctx.work_dir / f"{src.stem}_text.md"
    out.write_text(content, encoding="utf-8")
    return ToolResult(
        output_paths=[out],
        summary=f"Extracted {len(lines)} lines of text.",
        preview_text=content[:6000],
    )


def handle_document_convert(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    pandoc = find_binary("pandoc")
    if not pandoc:
        raise ToolError(
            "Pandoc is required for multi-format document conversion.",
            "Install Pandoc: winget install JohnMacFarlane.Pandoc",
        )
    src = files[0]
    target = str(opts.get("target_format", "docx")).lower().lstrip(".")
    out = ctx.work_dir / f"{src.stem}.{target}"
    ctx.progress(35, f"Converting {src.suffix} to .{target} via Pandoc...")
    cmd = [pandoc, str(src), "-o", str(out)]
    if target == "html":
        cmd.append("--standalone")
    code, _, err = ctx.run_subprocess(cmd)
    if code != 0 or not out.exists():
        raise ToolError("Pandoc conversion failed.", err[-300:])
    return ToolResult(output_paths=[out], summary=f"Converted {src.name} to .{target}.")


def handle_document_diff(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Compare two DOCX, TXT, MD, JSON, or CSV files locally using difflib."""
    if len(files) < 2:
        raise ToolError("Drop 2 documents to compare.", "Select original and modified versions.")

    def _read_lines(p: Path) -> List[str]:
        if p.suffix.lower() == ".docx":
            from docx import Document

            doc = Document(str(p))
            return [para.text for para in doc.paragraphs]
        return p.read_text(encoding="utf-8", errors="replace").splitlines()

    lines_a = _read_lines(files[0])
    lines_b = _read_lines(files[1])
    diff_lines = list(difflib.unified_diff(lines_a, lines_b, fromfile=files[0].name, tofile=files[1].name, lineterm=""))
    diff_txt = "\n".join(diff_lines) if diff_lines else "Files are identical."

    out = ctx.work_dir / "document_diff.txt"
    out.write_text(diff_txt, encoding="utf-8")

    html_rows = []
    for line in diff_lines[:400]:
        esc = html.escape(line)
        if line.startswith("+") and not line.startswith("+++"):
            html_rows.append(f'<div class="diff-add">{esc}</div>')
        elif line.startswith("-") and not line.startswith("---"):
            html_rows.append(f'<div class="diff-del">{esc}</div>')
        elif line.startswith("@@"):
            html_rows.append(f'<div class="diff-hunk">{esc}</div>')
        else:
            html_rows.append(f'<div class="diff-ctx">{esc}</div>')
    preview_html = (
        '<div class="diff-view">' + "".join(html_rows) + "</div>"
        if html_rows
        else '<div class="diff-view"><div class="diff-ctx">No differences found.</div></div>'
    )

    return ToolResult(
        output_paths=[out],
        summary=f"Found {len(diff_lines)} diff line(s) between {files[0].name} and {files[1].name}.",
        preview_text=diff_txt[:8000],
        preview_html=preview_html,
    )


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="office_to_pdf",
        name="Office to PDF (Word / PPT / Excel)",
        group="Convert",
        description="Convert Word, PowerPoint, and Excel files to PDF using LibreOffice.",
        action_label="Convert to PDF",
        accepted_exts=(".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".odp", ".ods"),
        min_files=1,
        max_files=0,
        required_binaries=("soffice",),
        handler=handle_office_to_pdf,
    ),
    ToolSpec(
        id="office_compress",
        name="Compress Word / PowerPoint / Excel",
        group="Compress",
        description="Shrink embedded images inside .pptx, .docx, and .xlsx files without breaking layout.",
        action_label="Compress Office file",
        accepted_exts=(".pptx", ".docx", ".xlsx"),
        options=[
            ToolOption("quality", "JPEG quality (25–95)", "number", default=72, min_val=25, max_val=95),
            ToolOption("max_dim", "Max image edge (px)", "number", default=1600, min_val=600, max_val=4000),
        ],
        required_python=("PIL",),
        handler=handle_compress_office,
    ),
    ToolSpec(
        id="pptx_to_images",
        name="PowerPoint to images",
        group="Office",
        description="Export each slide of a presentation as PNG or JPG.",
        action_label="Export slides",
        accepted_exts=(".pptx", ".ppt", ".odp"),
        options=[
            ToolOption("format", "Image format", "select", default="png", choices=[{"value": "png", "label": "PNG"}, {"value": "jpg", "label": "JPG"}]),
            ToolOption("dpi", "Resolution (DPI)", "number", default=150, min_val=96, max_val=300),
        ],
        required_python=("fitz",),
        required_binaries=("soffice",),
        handler=handle_pptx_to_images,
    ),
    ToolSpec(
        id="images_to_pptx",
        name="Images to PowerPoint",
        group="Office",
        description="Place one image cleanly centered on each slide.",
        action_label="Create PowerPoint",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".bmp"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("aspect", "Slide aspect ratio", "select", default="16:9", choices=[{"value": "16:9", "label": "Widescreen (16:9)"}, {"value": "4:3", "label": "Standard (4:3)"}])
        ],
        required_python=("pptx", "PIL"),
        handler=handle_images_to_pptx,
    ),
    ToolSpec(
        id="slides_to_video",
        name="Slides to video",
        group="Office",
        description="Render a presentation into an MP4 slideshow video.",
        action_label="Create video",
        accepted_exts=(".pptx", ".ppt"),
        options=[ToolOption("seconds_per_slide", "Seconds per slide", "number", default=4, min_val=1, max_val=30)],
        required_python=("fitz",),
        required_binaries=("soffice", "ffmpeg"),
        handler=handle_slides_to_video,
    ),
    ToolSpec(
        id="office_extract_text",
        name="Extract text from PowerPoint / Word",
        group="Office",
        description="Pull all slide text, speaker notes, or document paragraphs into Markdown.",
        action_label="Extract text",
        accepted_exts=(".pptx", ".docx"),
        required_python=("pptx", "docx"),
        handler=handle_office_extract_text,
    ),
    ToolSpec(
        id="document_convert",
        name="Document converter (Pandoc)",
        group="Convert",
        description="Convert between Word (.docx), Markdown (.md), HTML, and EPUB.",
        action_label="Convert document",
        accepted_exts=(".docx", ".md", ".markdown", ".html", ".htm", ".epub", ".txt", ".rst"),
        options=[
            ToolOption(
                "target_format",
                "Convert to",
                "select",
                default="docx",
                choices=[
                    {"value": "docx", "label": "Word (.docx)"},
                    {"value": "md", "label": "Markdown (.md)"},
                    {"value": "html", "label": "Standalone HTML (.html)"},
                    {"value": "epub", "label": "EPUB e-book (.epub)"},
                ],
            )
        ],
        required_binaries=("pandoc",),
        handler=handle_document_convert,
    ),
    ToolSpec(
        id="document_diff",
        name="Compare documents (DOCX / Text / JSON)",
        group="Office",
        description="Line-by-line diff between two Word, Markdown, JSON, CSV, or plain text files.",
        action_label="Compare files",
        accepted_exts=(".docx", ".txt", ".md", ".json", ".csv", ".xml", ".yaml", ".yml", ".html"),
        min_files=2,
        max_files=2,
        required_python=("docx",),
        handler=handle_document_diff,
    ),
]
