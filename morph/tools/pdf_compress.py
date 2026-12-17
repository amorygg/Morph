"""PDF Compress, Flatten, Grayscale/Ink-Saver, and Repair tools."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import find_binary
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec, human_size, opt_float, opt_int


def _open_fitz(path: Path, password: str = ""):
    import pymupdf as fitz

    doc = fitz.open(path)
    if doc.is_encrypted:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ToolError("This PDF has a password.", "Enter the password to continue.", code="password_required")
    return doc


def _compress_with_gs(src: Path, dst: Path, preset: str, dpi: int, ctx: JobContext) -> bool:
    gs = find_binary("gs")
    if not gs:
        return False
    cmd = [
        gs,
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.4",
        f"-dPDFSETTINGS=/{preset}",
        "-dNOPAUSE",
        "-dQUIET",
        "-dBATCH",
        "-dDownsampleColorImages=true",
        f"-dColorImageResolution={dpi}",
        "-dDownsampleGrayImages=true",
        f"-dGrayImageResolution={dpi}",
        "-dDownsampleMonoImages=true",
        f"-dMonoImageResolution={max(dpi, 150)}",
        f"-sOutputFile={dst}",
        str(src),
    ]
    code, _, _ = ctx.run_subprocess(cmd)
    return code == 0 and dst.exists() and dst.stat().st_size > 0


def _compress_with_pymupdf(src: Path, dst: Path, jpeg_quality: int, max_dim: int, ctx: JobContext) -> None:
    """Pure-Python fallback PDF compressor: re-encodes embedded images and garbage-collects streams."""
    import pymupdf as fitz
    from PIL import Image

    doc = _open_fitz(src)
    try:
        seen_xrefs = set()
        total = doc.page_count
        for pno in range(total):
            ctx.progress(int(10 + (pno / max(total, 1)) * 75), f"Optimizing page {pno + 1}/{total}...")
            page = doc[pno]
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                try:
                    base = doc.extract_image(xref)
                    raw = base.get("image")
                    if not raw or len(raw) < 12000:
                        continue
                    im = Image.open(io.BytesIO(raw))
                    if im.mode in ("RGBA", "LA", "P"):
                        bg = Image.new("RGB", im.size, (255, 255, 255))
                        if im.mode == "P":
                            im = im.convert("RGBA")
                        bg.paste(im, mask=im.split()[-1] if im.mode in ("RGBA", "LA") else None)
                        im = bg
                    elif im.mode != "RGB":
                        im = im.convert("RGB")
                    if max_dim and max(im.size) > max_dim:
                        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)
                    new_bytes = buf.getvalue()
                    if len(new_bytes) < len(raw):
                        doc.update_stream(xref, new_bytes, compress=False)
                        doc.xref_set_key(xref, "Filter", "/DCTDecode")
                        doc.xref_set_key(xref, "ColorSpace", "/DeviceRGB")
                        doc.xref_set_key(xref, "BitsPerComponent", "8")
                        doc.xref_set_key(xref, "Width", str(im.width))
                        doc.xref_set_key(xref, "Height", str(im.height))
                        doc.xref_set_key(xref, "SMask", "null")
                except Exception:
                    continue
        doc.save(dst, garbage=4, deflate=True, clean=True)
    finally:
        doc.close()


def handle_pdf_compress(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src = files[0]
    password = opts.get("password", "")
    mode = str(opts.get("mode", "medium")).lower()
    target_kb = opt_float(opts, "target_kb", 500.0)

    # Unlock first if password given
    working_src = src
    if password:
        working_src = ctx.work_dir / "_unlocked.pdf"
        try:
            with pikepdf.open(src, password=password) as pdf:
                pdf.save(working_src)
        except pikepdf.PasswordError:
            raise ToolError("Incorrect PDF password.", "Re-enter the password and try again.", code="password_required")

    out = ctx.work_dir / f"{src.stem}_compressed.pdf"

    if mode == "lossless":
        ctx.progress(30, "Running lossless stream & object optimization...")
        try:
            with pikepdf.open(working_src) as pdf:
                pdf.remove_unreferenced_resources()
                pdf.save(
                    out,
                    compress_streams=True,
                    object_stream_mode=pikepdf.ObjectStreamMode.generate,
                    recompress_flate=True,
                    linearize=True,
                )
        except pikepdf.PasswordError:
            raise ToolError("This PDF has a password.", "Enter the password to continue.", code="password_required")
        return ToolResult(output_paths=[out], summary="Lossless optimization completed (no image quality lost).")

    if mode == "target":
        target_bytes = int(target_kb * 1024)
        tiers = [
            ("ebook", 150, 78, 1800),
            ("ebook", 120, 65, 1400),
            ("screen", 96, 52, 1100),
            ("screen", 72, 38, 850),
            ("screen", 55, 25, 650),
        ]
        best = None
        for idx, (preset, dpi, q, mdim) in enumerate(tiers):
            ctx.progress(15 + idx * 16, f"Trying compression level {idx + 1}/{len(tiers)} for <= {int(target_kb)} KB...")
            cand = ctx.work_dir / f"_cand_{idx}.pdf"
            used_gs = _compress_with_gs(working_src, cand, preset, dpi, ctx)
            if not used_gs:
                _compress_with_pymupdf(working_src, cand, q, mdim, ctx)
            if best is None or cand.stat().st_size < best.stat().st_size:
                best = cand
            if cand.stat().st_size <= target_bytes:
                best = cand
                break
        if best:
            best.replace(out)
        met = out.stat().st_size <= target_bytes
        note = (
            f"Reached target ({human_size(out.stat().st_size)} <= {int(target_kb)} KB)."
            if met
            else f"Best effort reached {human_size(out.stat().st_size)} (target was {int(target_kb)} KB)."
        )
        return ToolResult(output_paths=[out], summary=note)

    # Medium or aggressive
    if mode == "aggressive":
        preset, dpi, q, mdim = "screen", 96, 48, 1100
    else:
        preset, dpi, q, mdim = "ebook", 150, 72, 1600

    ctx.progress(25, f"Compressing PDF ({mode})...")
    used_gs = _compress_with_gs(working_src, out, preset, dpi, ctx)
    if not used_gs:
        _compress_with_pymupdf(working_src, out, q, mdim, ctx)

    # If compressed file somehow ended up larger than lossless pikepdf, use lossless
    if out.stat().st_size >= src.stat().st_size:
        lossless = ctx.work_dir / "_lossless.pdf"
        try:
            with pikepdf.open(working_src) as pdf:
                pdf.remove_unreferenced_resources()
                pdf.save(lossless, compress_streams=True, recompress_flate=True)
            if lossless.stat().st_size < out.stat().st_size:
                lossless.replace(out)
        except Exception:
            pass

    engine = "Ghostscript" if used_gs else "PyMuPDF + pikepdf"
    return ToolResult(output_paths=[out], summary=f"Compressed using {engine} ({mode} preset).")


def handle_pdf_flatten(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Bake form fields, annotations, and signatures permanently into page graphics."""
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    dpi = int(opts.get("dpi", 150) or 150)
    rasterize = bool(opts.get("rasterize", False))

    doc = _open_fitz(src, password)
    out = ctx.work_dir / f"{src.stem}_flattened.pdf"
    try:
        if rasterize:
            dst = fitz.open()
            total = doc.page_count
            for i in range(total):
                ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Flattening page {i + 1}/{total}...")
                page = doc[i]
                pix = page.get_pixmap(dpi=dpi, annots=True)
                np = dst.new_page(width=page.rect.width, height=page.rect.height)
                np.insert_image(np.rect, pixmap=pix)
            dst.save(out, garbage=4, deflate=True)
            dst.close()
        else:
            ctx.progress(45, "Baking form fields and annotations...")
            if hasattr(doc, "bake"):
                doc.bake(annots=True, widgets=True)
            else:
                for page in doc:
                    for w in list(page.widgets() or []):
                        page.delete_widget(w)
            doc.save(out, garbage=4, deflate=True)
    finally:
        doc.close()
    return ToolResult(output_paths=[out], summary="Flattened form fields and annotations permanently.")


def handle_pdf_grayscale(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Convert PDF to grayscale ink-saver or invert dark-mode slides for printing."""
    import pymupdf as fitz
    from PIL import Image, ImageOps

    src = files[0]
    password = opts.get("password", "")
    mode = str(opts.get("mode", "grayscale")).lower()
    dpi = int(opts.get("dpi", 150) or 150)

    doc = _open_fitz(src, password)
    dst = fitz.open()
    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Processing page {i + 1}/{total}...")
            page = doc[i]
            pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY if mode == "grayscale" else fitz.csRGB)
            im = Image.frombytes("L" if pix.n == 1 else "RGB", [pix.width, pix.height], pix.samples)
            if mode == "invert":
                im = ImageOps.invert(im.convert("RGB"))
            elif mode == "invert_gray":
                im = ImageOps.invert(im.convert("L"))
            elif mode == "bw":
                im = im.convert("L").point(lambda x: 0 if x < 175 else 255, "1").convert("L")
            buf = io.BytesIO()
            im.save(buf, format="JPEG" if mode != "bw" else "PNG", quality=85, optimize=True)
            np = dst.new_page(width=page.rect.width, height=page.rect.height)
            np.insert_image(np.rect, stream=buf.getvalue())
        out = ctx.work_dir / f"{src.stem}_{mode}.pdf"
        dst.save(out, garbage=4, deflate=True)
    finally:
        doc.close()
        dst.close()
    return ToolResult(output_paths=[out], summary=f"Created printer-friendly ({mode}) PDF.")


def handle_pdf_repair(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Recover damaged PDF cross-reference tables and streams using pikepdf (qpdf)."""
    import pikepdf

    src = files[0]
    password = opts.get("password", "")
    out = ctx.work_dir / f"{src.stem}_repaired.pdf"
    ctx.progress(30, "Inspecting and rebuilding PDF structure...")
    try:
        with pikepdf.open(src, password=password or "", attempt_recovery=True) as pdf:
            pages = len(pdf.pages)
            pdf.save(out, linearize=True, fix_metadata_version=True)
        return ToolResult(output_paths=[out], summary=f"Rebuilt PDF structure ({pages} pages recovered).")
    except pikepdf.PasswordError:
        raise ToolError("This PDF has a password.", "Enter the password to recover it.", code="password_required")
    except Exception as exc:
        raise ToolError(
            "Unable to repair this PDF.",
            f"The file appears severely truncated or is not a PDF ({exc}).",
        )


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="pdf_compress",
        name="Compress PDF",
        group="Compress",
        description="Shrink a PDF losslessly, by quality preset, or to a target file size (KB).",
        action_label="Compress PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "mode",
                "Compression mode",
                "select",
                default="medium",
                choices=[
                    {"value": "lossless", "label": "Lossless (strip unused data, keep original images)"},
                    {"value": "medium", "label": "Balanced (good quality, smaller file)"},
                    {"value": "aggressive", "label": "Strong (smallest file for uploads)"},
                    {"value": "target", "label": "Compress to target size (KB)"},
                ],
            ),
            ToolOption("target_kb", "Target size (KB)", "number", default=500, min_val=50, max_val=50000, show_when={"mode": ["target"]}),
        ],
        required_python=("pikepdf", "fitz"),
        handler=handle_pdf_compress,
    ),
    ToolSpec(
        id="pdf_flatten",
        name="Flatten PDF",
        group="Edit",
        description="Permanently bake filled forms, comments, and signatures so they cannot be altered.",
        action_label="Flatten PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption("rasterize", "Full raster flatten (renders each page as image)", "checkbox", default=False),
            ToolOption("dpi", "DPI (when rasterizing)", "number", default=150, min_val=72, max_val=300, show_when={"rasterize": ["true"]}),
        ],
        required_python=("fitz",),
        handler=handle_pdf_flatten,
    ),
    ToolSpec(
        id="pdf_grayscale",
        name="Grayscale & Ink-Saver PDF",
        group="Edit",
        description="Convert color PDFs to grayscale, crisp black-and-white, or invert dark-mode slides before printing.",
        action_label="Convert for printing",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "mode",
                "Style",
                "select",
                default="grayscale",
                choices=[
                    {"value": "grayscale", "label": "Grayscale (ink saver)"},
                    {"value": "bw", "label": "High-contrast black & white"},
                    {"value": "invert", "label": "Invert dark slides (color)"},
                    {"value": "invert_gray", "label": "Invert dark slides + grayscale"},
                ],
            ),
            ToolOption("dpi", "Resolution (DPI)", "number", default=150, min_val=96, max_val=300),
        ],
        required_python=("fitz", "PIL"),
        handler=handle_pdf_grayscale,
    ),
    ToolSpec(
        id="pdf_repair",
        name="Repair PDF",
        group="Edit",
        description="Rebuild damaged cross-reference tables and recover readable pages.",
        action_label="Repair PDF",
        accepted_exts=(".pdf",),
        required_python=("pikepdf",),
        handler=handle_pdf_repair,
    ),
]
