"""PDF Security, Signing, Redaction, Comparison, Metadata, and Asset Extraction."""
from __future__ import annotations

import base64
import difflib
import html
import io
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import has_python_module
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec


def _open_fitz(path: Path, password: str = ""):
    import pymupdf as fitz

    doc = fitz.open(path)
    if doc.is_encrypted:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ToolError("This PDF has a password.", "Enter the password to continue.", code="password_required")
    return doc


def handle_pdf_protect(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src = files[0]
    user_pw = str(opts.get("user_password", "")).strip()
    owner_pw = str(opts.get("owner_password", "")).strip() or user_pw
    if not user_pw:
        raise ToolError("Enter a password to protect this PDF.", "Type a password in the Password field.")

    out = ctx.work_dir / f"{src.stem}_protected.pdf"
    ctx.progress(40, "Encrypting PDF with AES-256...")
    with pikepdf.open(src) as pdf:
        pdf.save(
            out,
            encryption=pikepdf.Encryption(user=user_pw, owner=owner_pw, R=6),
        )
    return ToolResult(output_paths=[out], summary="Protected PDF with AES-256 encryption.")


def handle_pdf_unlock(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src = files[0]
    password = str(opts.get("password", "")).strip()
    out = ctx.work_dir / f"{src.stem}_unlocked.pdf"
    ctx.progress(40, "Unlocking PDF...")
    try:
        with pikepdf.open(src, password=password) as pdf:
            pdf.save(out)
    except pikepdf.PasswordError:
        raise ToolError(
            "This PDF has a password (or the password entered is incorrect).",
            "Enter the correct password and try again.",
            code="password_required",
        )
    return ToolResult(output_paths=[out], summary="Removed password protection from PDF.")


def handle_pdf_sign(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    sig_b64 = str(opts.get("signature_b64", "")).strip()
    page_num = max(1, int(opts.get("page", 1) or 1))
    x_pct = float(opts.get("x", 65) or 65) / 100.0
    y_pct = float(opts.get("y", 80) or 80) / 100.0
    w_pct = float(opts.get("width", 22) or 22) / 100.0
    signer_label = str(opts.get("signer_label", "")).strip()

    if not sig_b64 and not signer_label:
        raise ToolError("Draw your signature or enter a signature text.", "Use the signature pad below.")

    doc = _open_fitz(src, password)
    try:
        pno = min(page_num - 1, doc.page_count - 1)
        page = doc[pno]
        r = page.rect
        sig_w = r.width * w_pct
        sig_h = sig_w * 0.42
        x0 = max(12, min(r.width - sig_w - 12, r.width * x_pct))
        y0 = max(12, min(r.height - sig_h - 12, r.height * y_pct))
        box = fitz.Rect(x0, y0, x0 + sig_w, y0 + sig_h)

        if sig_b64:
            raw = base64.b64decode(sig_b64.split(",", 1)[-1])
            page.insert_image(box, stream=raw, overlay=True)
        if signer_label:
            page.insert_text(
                fitz.Point(x0, box.y1 + 11),
                signer_label,
                fontsize=9,
                color=(0.11, 0.15, 0.22),
            )

        out = ctx.work_dir / f"{src.stem}_signed.pdf"
        doc.save(out, garbage=3, deflate=True)
    finally:
        doc.close()

    return ToolResult(output_paths=[out], summary=f"Placed signature on page {pno + 1}.")


def handle_pdf_redact(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Permanently remove matched words/phrases from PDF text & graphics."""
    import pymupdf as fitz

    src = files[0]
    password = opts.get("password", "")
    terms_raw = str(opts.get("terms", "")).strip()
    if not terms_raw:
        raise ToolError("Enter at least one word or phrase to redact.", "Separate multiple terms with new lines or commas.")

    terms = [t.strip() for line in terms_raw.splitlines() for t in line.split(",") if t.strip()]
    doc = _open_fitz(src, password)
    hits = 0
    try:
        total = doc.page_count
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Scanning page {i + 1}/{total}...")
            page = doc[i]
            for term in terms:
                rects = page.search_for(term)
                for rect in rects:
                    page.add_redact_annot(rect, fill=(0, 0, 0))
                    hits += 1
            if hits:
                page.apply_redactions()
        out = ctx.work_dir / f"{src.stem}_redacted.pdf"
        doc.save(out, garbage=4, deflate=True)
    finally:
        doc.close()
    return ToolResult(output_paths=[out], summary=f"Permanently redacted {hits} match(es) across {total} page(s).")


def handle_pdf_compare(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Compare two PDFs with both line-by-line text diff and visual pixel diff overlay."""
    import pymupdf as fitz
    from PIL import Image, ImageChops

    if len(files) < 2:
        raise ToolError("Drop 2 PDF files to compare.", "Select version A and version B.")

    doc_a = _open_fitz(files[0])
    doc_b = _open_fitz(files[1])
    outputs: List[Path] = []
    try:
        text_a = "\n".join(p.get_text("text") for p in doc_a).splitlines()
        text_b = "\n".join(p.get_text("text") for p in doc_b).splitlines()

        ctx.progress(30, "Computing text differences...")
        diff_lines = list(
            difflib.unified_diff(text_a, text_b, fromfile=files[0].name, tofile=files[1].name, lineterm="")
        )
        diff_txt = "\n".join(diff_lines) if diff_lines else "No text differences found."

        # Visual diff PDF
        ctx.progress(55, "Rendering visual page comparison...")
        max_pages = max(doc_a.page_count, doc_b.page_count)
        visual_pdf = fitz.open()
        changed_pages = 0
        for i in range(max_pages):
            ctx.progress(55 + int(((i + 1) / max(max_pages, 1)) * 35), f"Comparing page {i + 1}/{max_pages}...")
            im_a = (
                Image.open(io.BytesIO(doc_a[i].get_pixmap(dpi=110).tobytes("png"))).convert("RGB")
                if i < doc_a.page_count
                else Image.new("RGB", (800, 1100), (255, 255, 255))
            )
            im_b = (
                Image.open(io.BytesIO(doc_b[i].get_pixmap(dpi=110).tobytes("png"))).convert("RGB")
                if i < doc_b.page_count
                else Image.new("RGB", im_a.size, (255, 255, 255))
            )
            if im_a.size != im_b.size:
                im_b = im_b.resize(im_a.size)
            diff = ImageChops.difference(im_a, im_b)
            bbox = diff.getbbox()
            if bbox:
                changed_pages += 1
            # Highlight visual diffs in crisp red over dimmed version B
            mask = diff.convert("L").point(lambda v: 200 if v > 18 else 0)
            highlight = Image.new("RGB", im_b.size, (179, 38, 30))
            overlay = Image.composite(highlight, im_b, mask)
            buf = io.BytesIO()
            overlay.save(buf, format="JPEG", quality=85)
            page = visual_pdf.new_page(width=im_b.width * 72 / 110, height=im_b.height * 72 / 110)
            page.insert_image(page.rect, stream=buf.getvalue())

        visual_out = ctx.work_dir / "visual_diff.pdf"
        visual_pdf.save(visual_out, garbage=3, deflate=True)
        visual_pdf.close()
        outputs.append(visual_out)
    finally:
        doc_a.close()
        doc_b.close()

    # Build clean diff HTML preview
    html_rows = []
    for line in diff_lines[:350]:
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
        else '<div class="diff-view"><div class="diff-ctx">Identical text content.</div></div>'
    )

    return ToolResult(
        output_paths=outputs,
        summary=f"Compared {max_pages} page(s): {changed_pages} visual change(s), {len(diff_lines)} text diff line(s).",
        preview_text=diff_txt[:8000],
        preview_html=preview_html,
    )


def handle_pdf_metadata(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src = files[0]
    password = opts.get("password", "")
    action = str(opts.get("action", "strip")).lower()
    out = ctx.work_dir / f"{src.stem}_meta.pdf"

    try:
        with pikepdf.open(src, password=password or "") as pdf:
            if action == "strip":
                for k in list(pdf.docinfo.keys()):
                    del pdf.docinfo[k]
                with pdf.open_metadata() as xmp:
                    for k in list(xmp.keys()):
                        del xmp[k]
                msg = "Stripped all document and XMP metadata."
            else:
                mapping = {
                    "/Title": opts.get("title", ""),
                    "/Author": opts.get("author", ""),
                    "/Subject": opts.get("subject", ""),
                    "/Keywords": opts.get("keywords", ""),
                }
                for key, val in mapping.items():
                    if str(val).strip():
                        pdf.docinfo[key] = str(val).strip()
                msg = "Updated PDF metadata fields."
            pdf.save(out)
    except pikepdf.PasswordError:
        raise ToolError("This PDF has a password.", "Enter the password to edit metadata.", code="password_required")

    return ToolResult(output_paths=[out], summary=msg)


def handle_extract_assets(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Extract all embedded full-resolution images from a PDF, DOCX, or PPTX."""
    import zipfile

    src = files[0]
    ext = src.suffix.lower()
    outputs: List[Path] = []

    if ext == ".pdf":
        import pymupdf as fitz

        doc = _open_fitz(src, opts.get("password", ""))
        try:
            seen = set()
            idx = 0
            for pno in range(doc.page_count):
                ctx.progress(int(((pno + 1) / max(doc.page_count, 1)) * 90), f"Scanning page {pno + 1}...")
                for info in doc[pno].get_images(full=True):
                    xref = info[0]
                    if xref in seen:
                        continue
                    seen.add(xref)
                    base = doc.extract_image(xref)
                    if base and base.get("image"):
                        idx += 1
                        img_ext = base.get("ext", "png")
                        out = ctx.work_dir / f"{src.stem}_img{idx:03d}.{img_ext}"
                        out.write_bytes(base["image"])
                        outputs.append(out)
        finally:
            doc.close()
    elif ext in (".docx", ".pptx", ".xlsx") and zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as zf:
            media = [n for n in zf.namelist() if "/media/" in n and not n.endswith("/")]
            for i, name in enumerate(media, 1):
                ctx.progress(int((i / max(len(media), 1)) * 90), f"Extracting {Path(name).name}...")
                out = ctx.work_dir / Path(name).name
                out.write_bytes(zf.read(name))
                outputs.append(out)
    else:
        raise ToolError("Unsupported file for asset extraction.", "Drop a PDF, DOCX, PPTX, or XLSX file.")

    if not outputs:
        raise ToolError("No embedded images were found in this file.")
    return ToolResult(output_paths=outputs, summary=f"Extracted {len(outputs)} embedded image(s).")


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="pdf_protect",
        name="Protect PDF",
        group="Security",
        description="Lock a PDF with AES-256 password encryption.",
        action_label="Protect PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption("user_password", "Open password", "password", placeholder="Password required to view"),
            ToolOption("owner_password", "Owner password (optional)", "password", placeholder="Leave blank to match"),
        ],
        required_python=("pikepdf",),
        handler=handle_pdf_protect,
    ),
    ToolSpec(
        id="pdf_unlock",
        name="Unlock PDF",
        group="Security",
        description="Remove password protection from a PDF you have the password for.",
        action_label="Unlock PDF",
        accepted_exts=(".pdf",),
        options=[ToolOption("password", "Current PDF password", "password", placeholder="Enter password")],
        required_python=("pikepdf",),
        handler=handle_pdf_unlock,
    ),
    ToolSpec(
        id="pdf_sign",
        name="Sign PDF",
        group="Security",
        description="Draw or stamp your signature onto a PDF page.",
        action_label="Sign PDF",
        accepted_exts=(".pdf",),
        ui_mode="sign_pdf",
        options=[
            ToolOption("page", "Page number", "number", default=1, min_val=1, max_val=9999),
            ToolOption("x", "Horizontal position (%)", "number", default=65, min_val=5, max_val=90),
            ToolOption("y", "Vertical position (%)", "number", default=80, min_val=5, max_val=92),
            ToolOption("width", "Signature width (%)", "number", default=22, min_val=8, max_val=60),
            ToolOption("signer_label", "Name / date caption (optional)", "text", placeholder="e.g. Amory · Dec 18, 2026"),
        ],
        required_python=("fitz",),
        handler=handle_pdf_sign,
    ),
    ToolSpec(
        id="pdf_redact",
        name="Redact PDF",
        group="Security",
        description="Permanently black out and erase matching words or numbers from a PDF.",
        action_label="Redact PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "terms",
                "Words, emails, or numbers to erase",
                "textarea",
                placeholder="One term per line or comma-separated",
            )
        ],
        required_python=("fitz",),
        handler=handle_pdf_redact,
    ),
    ToolSpec(
        id="pdf_compare",
        name="Compare PDFs",
        group="Security",
        description="Compare two PDF versions with both text diff and visual pixel diff overlay.",
        action_label="Compare PDFs",
        accepted_exts=(".pdf",),
        min_files=2,
        max_files=2,
        required_python=("fitz", "PIL"),
        handler=handle_pdf_compare,
    ),
    ToolSpec(
        id="pdf_metadata",
        name="PDF metadata editor & scrubber",
        group="Security",
        description="Strip all hidden author/software metadata or edit Title, Author, and Subject.",
        action_label="Update metadata",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "action",
                "Action",
                "select",
                default="strip",
                choices=[
                    {"value": "strip", "label": "Strip all hidden metadata"},
                    {"value": "edit", "label": "Set Title / Author / Subject"},
                ],
            ),
            ToolOption("title", "Title", "text", show_when={"action": ["edit"]}),
            ToolOption("author", "Author", "text", show_when={"action": ["edit"]}),
            ToolOption("subject", "Subject", "text", show_when={"action": ["edit"]}),
            ToolOption("keywords", "Keywords", "text", show_when={"action": ["edit"]}),
        ],
        required_python=("pikepdf",),
        handler=handle_pdf_metadata,
    ),
    ToolSpec(
        id="extract_assets",
        name="Extract embedded images",
        group="Security",
        description="Pull every full-resolution embedded image out of a PDF, Word, PowerPoint, or Excel file.",
        action_label="Extract images",
        accepted_exts=(".pdf", ".docx", ".pptx", ".xlsx"),
        required_python=("fitz",),
        handler=handle_extract_assets,
    ),
]
