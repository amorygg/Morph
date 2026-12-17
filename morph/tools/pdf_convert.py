"""PDF Conversion tools: Images->PDF, Scan->PDF, PDF->Images/Word/PPTX/Excel/Markdown/PDF-A, HTML/URL->PDF."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import find_binary, has_python_module
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec


def _open_fitz(path: Path, password: str = ""):
    import pymupdf as fitz

    doc = fitz.open(path)
    if doc.is_encrypted:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ToolError("This PDF has a password.", "Enter the password to continue.", code="password_required")
    return doc


def handle_images_to_pdf(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import img2pdf
    from PIL import Image, ImageOps

    if has_python_module("pillow_heif"):
        import pillow_heif

        pillow_heif.register_heif_opener()

    page_size = str(opts.get("page_size", "fit")).upper()
    prepared: List[bytes] = []

    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 75), f"Preparing {f.name}...")
        with Image.open(f) as im:
            im = ImageOps.exif_transpose(im)
            # img2pdf rejects alpha channels; flatten cleanly onto white
            if im.mode in ("RGBA", "LA", "P") or f.suffix.lower() not in (".jpg", ".jpeg"):
                if im.mode in ("RGBA", "LA"):
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    bg.paste(im, mask=im.split()[-1])
                    im = bg
                elif im.mode != "RGB":
                    im = im.convert("RGB")
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=95)
                prepared.append(buf.getvalue())
            else:
                prepared.append(f.read_bytes())

    layout_fun = None
    if page_size == "A4":
        layout_fun = img2pdf.get_layout_fun((img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297)))
    elif page_size == "LETTER":
        layout_fun = img2pdf.get_layout_fun((img2pdf.in_to_pt(8.5), img2pdf.in_to_pt(11)))

    out = ctx.work_dir / (f"{files[0].stem}.pdf" if len(files) == 1 else "images_combined.pdf")
    ctx.progress(88, "Building lossless PDF...")
    with out.open("wb") as fp:
        if layout_fun:
            fp.write(img2pdf.convert(prepared, layout_fun=layout_fun))
        else:
            fp.write(img2pdf.convert(prepared))
    return ToolResult(output_paths=[out], summary=f"Combined {len(files)} image(s) into PDF.")


def handle_scan_to_pdf(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Turn phone photos of paper into a clean, flattened, contrast-enhanced PDF using OpenCV + img2pdf."""
    import cv2
    import img2pdf
    import numpy as np

    enhance = bool(opts.get("enhance", True))
    auto_crop = bool(opts.get("auto_crop", True))
    color_mode = str(opts.get("color_mode", "document"))

    pages_bytes: List[bytes] = []

    def _order_points(pts):
        rect = np.zeros((4, 2), dtype="float32")
        s = pts.sum(axis=1)
        rect[0] = pts[np.argmin(s)]
        rect[2] = pts[np.argmax(s)]
        diff = np.diff(pts, axis=1)
        rect[1] = pts[np.argmin(diff)]
        rect[3] = pts[np.argmax(diff)]
        return rect

    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 80), f"Scanning {f.name}...")
        data = np.frombuffer(f.read_bytes(), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None:
            # Fallback via Pillow + pillow_heif (handles HEIC/HEIF, WebP variants, etc.)
            from PIL import Image, ImageOps

            if has_python_module("pillow_heif"):
                try:
                    import pillow_heif

                    pillow_heif.register_heif_opener()
                except Exception:
                    pass
            try:
                with Image.open(f) as pil_im:
                    pil_im = ImageOps.exif_transpose(pil_im).convert("RGB")
                    img = cv2.cvtColor(np.array(pil_im), cv2.COLOR_RGB2BGR)
            except Exception:
                img = None
        if img is None:
            raise ToolError(f"Could not decode image '{f.name}'.")

        if auto_crop:
            h, w = img.shape[:2]
            ratio = h / 800.0 if h > 800 else 1.0
            small = cv2.resize(img, (int(w / ratio), int(h / ratio)))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            blurred = cv2.GaussianBlur(gray, (5, 5), 0)
            edged = cv2.Canny(blurred, 60, 180)
            contours, _ = cv2.findContours(edged, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            contours = sorted(contours, key=cv2.contourArea, reverse=True)[:5]
            doc_cnt = None
            for c in contours:
                peri = cv2.arcLength(c, True)
                approx = cv2.approxPolyDP(c, 0.02 * peri, True)
                if len(approx) == 4 and cv2.contourArea(approx) > (small.shape[0] * small.shape[1] * 0.2):
                    doc_cnt = approx.reshape(4, 2) * ratio
                    break
            if doc_cnt is not None:
                rect = _order_points(doc_cnt)
                (tl, tr, br, bl) = rect
                max_w = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
                max_h = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
                if max_w > 100 and max_h > 100:
                    dst_pts = np.array([[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]], dtype="float32")
                    M = cv2.getPerspectiveTransform(rect, dst_pts)
                    img = cv2.warpPerspective(img, M, (max_w, max_h))

        if enhance:
            if color_mode == "bw":
                g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                img = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 11)
            elif color_mode == "document":
                # Clean shadow removal while keeping readable color
                planes = cv2.split(img)
                result_planes = []
                for plane in planes:
                    dilated = cv2.dilate(plane, np.ones((7, 7), np.uint8))
                    bg = cv2.medianBlur(dilated, 21)
                    diff = 255 - cv2.absdiff(plane, bg)
                    norm = cv2.normalize(diff, None, alpha=0, beta=255, norm_type=cv2.NORM_MINMAX)
                    result_planes.append(norm)
                img = cv2.merge(result_planes)

        ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if ok:
            pages_bytes.append(enc.tobytes())

    out = ctx.work_dir / "scanned_document.pdf"
    layout_fun = img2pdf.get_layout_fun((img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297)))
    out.write_bytes(img2pdf.convert(pages_bytes, layout_fun=layout_fun))
    return ToolResult(output_paths=[out], summary=f"Scanned {len(files)} photo(s) into clean A4 PDF.")


def handle_pdf_to_images(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    fmt = str(opts.get("format", "jpg")).lower()
    dpi = int(opts.get("dpi", 150) or 150)

    doc = _open_fitz(src, password)
    outputs: List[Path] = []
    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 92), f"Rendering page {i + 1}/{total}...")
            pix = doc[i].get_pixmap(dpi=dpi)
            ext = "jpg" if fmt in ("jpg", "jpeg") else "png"
            out = ctx.work_dir / f"{src.stem}_page{i + 1:03d}.{ext}"
            if ext == "jpg":
                pix.save(str(out), output="jpeg", jpg_quality=90)
            else:
                pix.save(str(out))
            outputs.append(out)
    finally:
        doc.close()
    return ToolResult(output_paths=outputs, summary=f"Exported {len(outputs)} {fmt.upper()} image(s) at {dpi} DPI.")


def handle_pdf_to_word(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    from pdf2docx import Converter

    src = files[0]
    out = ctx.work_dir / f"{src.stem}.docx"
    ctx.progress(20, "Converting PDF layout to Word (.docx)...")
    cv = Converter(str(src))
    try:
        cv.convert(str(out))
    finally:
        cv.close()
    return ToolResult(output_paths=[out], summary="Converted PDF to editable Word document.")


def handle_pdf_to_pptx(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz
    from pptx import Presentation
    from pptx.util import Inches

    src = files[0]
    password = opts.get("password", "")
    dpi = int(opts.get("dpi", 150) or 150)

    doc = _open_fitz(src, password)
    prs = Presentation()
    blank = prs.slide_layouts[6]
    try:
        total = doc.page_count
        if total > 0:
            r = doc[0].rect
            prs.slide_width = Inches(r.width / 72.0)
            prs.slide_height = Inches(r.height / 72.0)
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Placing page {i + 1}/{total} on slide...")
            pix = doc[i].get_pixmap(dpi=dpi)
            img_stream = io.BytesIO(pix.tobytes("png"))
            slide = prs.slides.add_slide(blank)
            slide.shapes.add_picture(img_stream, 0, 0, width=prs.slide_width, height=prs.slide_height)
    finally:
        doc.close()
    out = ctx.work_dir / f"{src.stem}.pptx"
    prs.save(str(out))
    return ToolResult(output_paths=[out], summary=f"Created PowerPoint with {len(prs.slides)} slide(s).")


def handle_pdf_to_excel(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz
    import openpyxl

    src = files[0]
    password = opts.get("password", "")
    doc = _open_fitz(src, password)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    tables_found = 0

    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 88), f"Scanning page {i + 1}/{total} for tables...")
            page = doc[i]
            found = page.find_tables()
            for t_idx, table in enumerate(found.tables):
                rows = table.extract()
                if not rows:
                    continue
                tables_found += 1
                ws = wb.create_sheet(title=f"P{i+1}_T{t_idx+1}"[:31])
                for row in rows:
                    ws.append([cell if cell is not None else "" for cell in row])
        if tables_found == 0:
            # Fallback: dump lines by page so user still gets structured text in Excel
            ws = wb.create_sheet(title="Extracted_Text")
            for i in range(total):
                for line in doc[i].get_text("text").splitlines():
                    if line.strip():
                        ws.append([f"Page {i+1}", line.strip()])
    finally:
        doc.close()

    out = ctx.work_dir / f"{src.stem}.xlsx"
    wb.save(str(out))
    summary = (
        f"Extracted {tables_found} table(s) into Excel sheets."
        if tables_found
        else "No ruled tables detected; exported text lines into Excel."
    )
    return ToolResult(output_paths=[out], summary=summary)


def handle_pdf_to_markdown(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf4llm

    src = files[0]
    ctx.progress(30, "Extracting structured Markdown...")
    md = pymupdf4llm.to_markdown(str(src))
    out = ctx.work_dir / f"{src.stem}.md"
    out.write_text(md, encoding="utf-8")
    return ToolResult(
        output_paths=[out],
        summary=f"Extracted {len(md.splitlines())} lines of Markdown.",
        preview_text=md[:6000],
    )


def handle_pdf_to_pdfa(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    src = files[0]
    out = ctx.work_dir / f"{src.stem}_pdfa.pdf"
    gs = find_binary("gs")
    if gs:
        ctx.progress(35, "Converting to PDF/A-2b via Ghostscript...")
        cmd = [
            gs,
            "-dPDFA=2",
            "-dBATCH",
            "-dNOPAUSE",
            "-dNOOUTERSAVE",
            "-sProcessColorModel=DeviceRGB",
            "-sDEVICE=pdfwrite",
            "-dPDFACompatibilityPolicy=1",
            f"-sOutputFile={out}",
            str(src),
        ]
        code, _, err = ctx.run_subprocess(cmd)
        if code != 0 or not out.exists():
            raise ToolError("Ghostscript PDF/A conversion failed.", err[-300:])
        return ToolResult(output_paths=[out], summary="Converted to archival PDF/A-2b format.")
    raise ToolError(
        "Ghostscript is required for PDF/A conversion.",
        "Install with: winget install ArtifexSoftware.Ghostscript",
    )


def handle_html_to_pdf(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    url = str(opts.get("url", "")).strip()
    html_file = files[0] if files else None
    if not url and not html_file:
        raise ToolError("Provide a URL or drop an HTML file.", "Enter https://... or drop an .html file.")

    out = ctx.work_dir / (f"{html_file.stem}.pdf" if html_file else "webpage.pdf")

    if has_python_module("playwright"):
        from playwright.sync_api import sync_playwright

        ctx.progress(25, "Launching headless Chromium via Playwright...")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            target = url if url else html_file.resolve().as_uri()
            ctx.progress(55, f"Loading {target}...")
            page.goto(target, wait_until="networkidle", timeout=45000)
            ctx.progress(85, "Printing to PDF...")
            page.pdf(path=str(out), format="A4", print_background=True)
            browser.close()
        return ToolResult(output_paths=[out], summary="Saved page to PDF via Playwright.")

    if html_file and has_python_module("weasyprint"):
        import weasyprint

        ctx.progress(40, "Rendering local HTML with WeasyPrint...")
        weasyprint.HTML(filename=str(html_file)).write_pdf(str(out))
        return ToolResult(output_paths=[out], summary="Rendered local HTML to PDF via WeasyPrint.")

    raise ToolError(
        "Playwright (or WeasyPrint for local HTML) is not installed.",
        "Run: pip install playwright && playwright install chromium",
    )


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="images_to_pdf",
        name="Images to PDF",
        group="Convert",
        description="Combine JPG, PNG, WebP, or HEIC images into a single lossless PDF.",
        action_label="Create PDF",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tiff", ".tif"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption(
                "page_size",
                "Page size",
                "select",
                default="fit",
                choices=[
                    {"value": "fit", "label": "Match image size (original)"},
                    {"value": "A4", "label": "Fit on A4"},
                    {"value": "LETTER", "label": "Fit on US Letter"},
                ],
            )
        ],
        required_python=("img2pdf", "PIL"),
        handler=handle_images_to_pdf,
    ),
    ToolSpec(
        id="pdf_scan",
        name="Scan photos to PDF",
        group="Organize",
        description="Auto-crop paper edges and remove shadows from phone photos into an A4 PDF.",
        action_label="Scan to PDF",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("auto_crop", "Auto-detect & straighten paper edges", "checkbox", default=True),
            ToolOption("enhance", "Remove shadows & brighten paper", "checkbox", default=True),
            ToolOption(
                "color_mode",
                "Scan look",
                "select",
                default="document",
                choices=[
                    {"value": "document", "label": "Clean color document"},
                    {"value": "bw", "label": "Crisp black & white scan"},
                ],
            ),
        ],
        required_python=("cv2", "img2pdf"),
        handler=handle_scan_to_pdf,
    ),
    ToolSpec(
        id="pdf_to_images",
        name="PDF to JPG / PNG",
        group="Convert",
        description="Render every PDF page into a crisp image file.",
        action_label="Export images",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "format",
                "Image format",
                "select",
                default="jpg",
                choices=[{"value": "jpg", "label": "JPG"}, {"value": "png", "label": "PNG"}],
            ),
            ToolOption("dpi", "Resolution (DPI)", "number", default=150, min_val=72, max_val=400),
        ],
        required_python=("fitz",),
        handler=handle_pdf_to_images,
    ),
    ToolSpec(
        id="pdf_to_word",
        name="PDF to Word",
        group="Convert",
        description="Convert a digital PDF into an editable .docx file (complex layouts may shift).",
        action_label="Convert to Word",
        accepted_exts=(".pdf",),
        required_python=("pdf2docx",),
        handler=handle_pdf_to_word,
    ),
    ToolSpec(
        id="pdf_to_pptx",
        name="PDF to PowerPoint",
        group="Convert",
        description="Place each PDF page onto a PowerPoint slide.",
        action_label="Convert to PowerPoint",
        accepted_exts=(".pdf",),
        options=[ToolOption("dpi", "Slide resolution (DPI)", "number", default=150, min_val=96, max_val=300)],
        required_python=("fitz", "pptx"),
        handler=handle_pdf_to_pptx,
    ),
    ToolSpec(
        id="pdf_to_excel",
        name="PDF to Excel",
        group="Convert",
        description="Detect tables inside a PDF and export them to Excel sheets.",
        action_label="Extract to Excel",
        accepted_exts=(".pdf",),
        required_python=("fitz", "openpyxl"),
        handler=handle_pdf_to_excel,
    ),
    ToolSpec(
        id="pdf_to_markdown",
        name="PDF to Markdown",
        group="Convert",
        description="Extract headings, lists, and tables as clean Markdown text.",
        action_label="Extract Markdown",
        accepted_exts=(".pdf",),
        required_python=("pymupdf4llm",),
        handler=handle_pdf_to_markdown,
    ),
    ToolSpec(
        id="pdf_to_pdfa",
        name="PDF to PDF/A",
        group="Convert",
        description="Convert a PDF into an ISO archival PDF/A-2b copy.",
        action_label="Create PDF/A",
        accepted_exts=(".pdf",),
        required_binaries=("gs",),
        handler=handle_pdf_to_pdfa,
    ),
    ToolSpec(
        id="html_to_pdf",
        name="HTML / URL to PDF",
        group="Convert",
        description="Save a live web page address or local HTML file as a PDF.",
        action_label="Save as PDF",
        accepted_exts=(".html", ".htm"),
        min_files=0,
        max_files=1,
        ui_mode="no_file",
        options=[ToolOption("url", "Web page URL (or drop an .html file)", "text", placeholder="https://example.com")],
        any_python=("playwright", "weasyprint"),
        handler=handle_html_to_pdf,
    ),
]
