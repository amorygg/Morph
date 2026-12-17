"""PDF Organize & Layout tools powered by pikepdf + PyMuPDF."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List

from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec, opt_float, opt_int, parse_page_selection


def _open_pikepdf(path: Path, password: str = ""):
    import pikepdf

    try:
        return pikepdf.open(path, password=password or "")
    except pikepdf.PasswordError:
        raise ToolError(
            f"'{path.name}' is password-protected.",
            "Enter the PDF password below and run again.",
            code="password_required",
        )


def handle_pdf_merge(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    if len(files) < 2:
        raise ToolError("Select at least 2 PDF files to merge.", "Drop 2 or more PDF files in the order you want.")
    password = opts.get("password", "")
    out_path = ctx.work_dir / "merged.pdf"
    merged = pikepdf.Pdf.new()
    try:
        for i, f in enumerate(files):
            ctx.progress(int((i / len(files)) * 85), f"Merging {f.name}...")
            with _open_pikepdf(f, password) as src:
                merged.pages.extend(src.pages)
        ctx.progress(92, "Saving merged PDF...")
        merged.save(out_path, linearize=True)
        total = len(merged.pages)
    finally:
        merged.close()
    return ToolResult(output_paths=[out_path], summary=f"Merged {len(files)} files ({total} pages).")


def handle_pdf_split(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src_path = files[0]
    mode = opts.get("mode", "ranges")
    password = opts.get("password", "")
    outputs: List[Path] = []

    with _open_pikepdf(src_path, password) as src:
        total = len(src.pages)
        if total == 0:
            raise ToolError("This PDF has no pages.")

        if mode == "every_n":
            step = max(1, int(opts.get("every_n", 1) or 1))
            chunks = [list(range(i, min(i + step, total))) for i in range(0, total, step)]
            for idx, chunk in enumerate(chunks, 1):
                ctx.progress(int((idx / len(chunks)) * 90), f"Writing part {idx}/{len(chunks)}...")
                out = ctx.work_dir / f"{src_path.stem}_part{idx:03d}.pdf"
                dst = pikepdf.Pdf.new()
                for p in chunk:
                    dst.pages.append(src.pages[p])
                dst.save(out)
                dst.close()
                outputs.append(out)

        elif mode == "by_size":
            max_mb = max(0.2, float(opts.get("max_mb", 5) or 5))
            max_bytes = int(max_mb * 1024 * 1024)
            part_idx = 1
            current_pages: List[int] = []

            def _flush(pages_list: List[int], pnum: int) -> Path:
                out = ctx.work_dir / f"{src_path.stem}_chunk{pnum:03d}.pdf"
                dst = pikepdf.Pdf.new()
                for pg in pages_list:
                    dst.pages.append(src.pages[pg])
                dst.save(out, compress_streams=True)
                dst.close()
                return out

            for i in range(total):
                ctx.progress(int((i / total) * 90), f"Packing page {i + 1}/{total}...")
                candidate = current_pages + [i]
                probe = ctx.work_dir / "_probe.pdf"
                dst = pikepdf.Pdf.new()
                for pg in candidate:
                    dst.pages.append(src.pages[pg])
                dst.save(probe, compress_streams=True)
                dst.close()
                if probe.stat().st_size > max_bytes and current_pages:
                    outputs.append(_flush(current_pages, part_idx))
                    part_idx += 1
                    current_pages = [i]
                else:
                    current_pages = candidate
                probe.unlink(missing_ok=True)
            if current_pages:
                outputs.append(_flush(current_pages, part_idx))

        elif mode == "bookmarks":
            import pymupdf as fitz

            doc = fitz.open(src_path)
            if doc.is_encrypted and password:
                doc.authenticate(password)
            toc = doc.get_toc()
            doc.close()
            top = [(title, pg - 1) for lvl, title, pg in toc if lvl == 1 and 1 <= pg <= total]
            if not top:
                raise ToolError(
                    "This PDF has no top-level bookmarks.",
                    "Switch split mode to Page ranges or Every N pages.",
                )
            for idx, (title, start_pg) in enumerate(top):
                end_pg = top[idx + 1][1] if idx + 1 < len(top) else total
                if end_pg <= start_pg:
                    continue
                ctx.progress(int((idx / len(top)) * 90), f"Extracting '{title}'...")
                safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in title).strip()[:40] or f"ch{idx+1}"
                out = ctx.work_dir / f"{idx+1:02d}_{safe}.pdf"
                dst = pikepdf.Pdf.new()
                for pg in range(start_pg, end_pg):
                    dst.pages.append(src.pages[pg])
                dst.save(out)
                dst.close()
                outputs.append(out)

        else:  # ranges (each comma group becomes a file, or single range)
            spec = str(opts.get("ranges", "")).strip()
            if not spec:
                # Split every single page
                for i in range(total):
                    ctx.progress(int(((i + 1) / total) * 90), f"Splitting page {i + 1}/{total}...")
                    out = ctx.work_dir / f"{src_path.stem}_page{i+1:03d}.pdf"
                    dst = pikepdf.Pdf.new()
                    dst.pages.append(src.pages[i])
                    dst.save(out)
                    dst.close()
                    outputs.append(out)
            else:
                groups = [g.strip() for g in spec.split(",") if g.strip()]
                for idx, grp in enumerate(groups, 1):
                    ctx.progress(int((idx / len(groups)) * 90), f"Extracting group {grp}...")
                    indices = parse_page_selection(grp, total)
                    out = ctx.work_dir / f"{src_path.stem}_part{idx:02d}_{grp.replace('-', 'to')}.pdf"
                    dst = pikepdf.Pdf.new()
                    for p in indices:
                        dst.pages.append(src.pages[p])
                    dst.save(out)
                    dst.close()
                    outputs.append(out)

    return ToolResult(output_paths=outputs, summary=f"Split into {len(outputs)} PDF file(s).")


def handle_pdf_remove_pages(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src_path = files[0]
    password = opts.get("password", "")
    pages_spec = str(opts.get("pages", "")).strip()
    if not pages_spec:
        raise ToolError("Specify which pages to remove.", "Example: 1, 3-5")

    with _open_pikepdf(src_path, password) as src:
        total = len(src.pages)
        to_remove = set(parse_page_selection(pages_spec, total))
        keep = [i for i in range(total) if i not in to_remove]
        if not keep:
            raise ToolError("Cannot remove all pages from a PDF.", "Leave at least one page remaining.")
        out = ctx.work_dir / f"{src_path.stem}_trimmed.pdf"
        dst = pikepdf.Pdf.new()
        for i in keep:
            dst.pages.append(src.pages[i])
        dst.save(out)
        dst.close()
    return ToolResult(output_paths=[out], summary=f"Removed {len(to_remove)} page(s); {len(keep)} remaining.")


def handle_pdf_extract_pages(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src_path = files[0]
    password = opts.get("password", "")
    pages_spec = str(opts.get("pages", "")).strip()
    if not pages_spec:
        raise ToolError("Specify which pages to extract.", "Example: 1-3, 7")

    with _open_pikepdf(src_path, password) as src:
        total = len(src.pages)
        indices = parse_page_selection(pages_spec, total)
        out = ctx.work_dir / f"{src_path.stem}_extracted.pdf"
        dst = pikepdf.Pdf.new()
        for i in indices:
            dst.pages.append(src.pages[i])
        dst.save(out)
        dst.close()
    return ToolResult(output_paths=[out], summary=f"Extracted {len(indices)} page(s).")


def handle_pdf_organize(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Visual page reorder/rotate/delete via JSON page plan: [{'page': 1, 'rotate': 0}, ...]."""
    import pikepdf

    src_path = files[0]
    password = opts.get("password", "")
    plan_raw = opts.get("page_plan", "")

    with _open_pikepdf(src_path, password) as src:
        total = len(src.pages)
        if isinstance(plan_raw, str) and plan_raw.strip():
            plan = None
            try:
                parsed = json.loads(plan_raw)
                if isinstance(parsed, list):
                    plan = parsed
            except json.JSONDecodeError:
                pass
            if plan is None:
                indices = parse_page_selection(plan_raw, total)
                plan = [{"page": idx + 1, "rotate": 0} for idx in indices]
        elif isinstance(plan_raw, list):
            plan = plan_raw
        else:
            plan = [{"page": i + 1, "rotate": 0} for i in range(total)]

        if not plan:
            raise ToolError("Page plan is empty.", "Keep at least one page.")

        out = ctx.work_dir / f"{src_path.stem}_organized.pdf"
        dst = pikepdf.Pdf.new()
        for idx, item in enumerate(plan):
            if isinstance(item, dict):
                pg_num = opt_int(item, "page", 1)
                rot = opt_int(item, "rotate", 0) % 360
            else:
                try:
                    pg_num = int(item)
                    rot = 0
                except (TypeError, ValueError):
                    raise ToolError(f"Invalid page entry '{item}'.", f"Use page numbers between 1 and {total}.")
            if pg_num < 1 or pg_num > total:
                raise ToolError(f"Invalid page number {pg_num}.", f"Pages must be between 1 and {total}.")
            dst.pages.append(src.pages[pg_num - 1])
            if rot:
                dst.pages[-1].rotate(rot, relative=True)
            ctx.progress(int(((idx + 1) / len(plan)) * 90), f"Organizing page {idx + 1}/{len(plan)}...")
        dst.save(out)
        dst.close()
    return ToolResult(output_paths=[out], summary=f"Saved organized PDF with {len(plan)} page(s).")


def handle_pdf_rotate(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import pikepdf

    src_path = files[0]
    password = opts.get("password", "")
    angle = int(opts.get("angle", 90) or 90)
    pages_spec = str(opts.get("pages", "")).strip()

    with _open_pikepdf(src_path, password) as pdf:
        total = len(pdf.pages)
        targets = parse_page_selection(pages_spec, total) if pages_spec else list(range(total))
        for i in targets:
            pdf.pages[i].rotate(angle, relative=True)
        out = ctx.work_dir / f"{src_path.stem}_rotated.pdf"
        pdf.save(out)
    return ToolResult(output_paths=[out], summary=f"Rotated {len(targets)} page(s) by {angle}°.")


def handle_pdf_normalize(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Scale mixed PDF page sizes cleanly onto uniform A4 / Letter / Legal pages."""
    import pymupdf as fitz

    src_path = files[0]
    password = opts.get("password", "")
    size_key = str(opts.get("page_size", "A4")).upper()
    orientation = str(opts.get("orientation", "auto")).lower()

    sizes = {
        "A4": (595.28, 841.89),
        "LETTER": (612.0, 792.0),
        "LEGAL": (612.0, 1008.0),
        "A3": (841.89, 1190.55),
    }
    base_w, base_h = sizes.get(size_key, sizes["A4"])

    src = fitz.open(src_path)
    if src.is_encrypted:
        if not password or not src.authenticate(password):
            src.close()
            raise ToolError("This PDF has a password.", "Enter the password to continue.", code="password_required")

    dst = fitz.open()
    try:
        total = src.page_count
        for i in range(total):
            ctx.progress(int(((i + 1) / max(total, 1)) * 90), f"Normalizing page {i + 1}/{total}...")
            sp = src[i]
            is_landscape = sp.rect.width > sp.rect.height
            if orientation == "landscape" or (orientation == "auto" and is_landscape):
                tw, th = max(base_w, base_h), min(base_w, base_h)
            else:
                tw, th = min(base_w, base_h), max(base_w, base_h)
            np = dst.new_page(width=tw, height=th)
            np.show_pdf_page(np.rect, src, i, keep_proportion=True)
        out = ctx.work_dir / f"{src_path.stem}_{size_key.lower()}.pdf"
        dst.save(out, garbage=3, deflate=True)
    finally:
        src.close()
        dst.close()
    return ToolResult(output_paths=[out], summary=f"Normalized {total} page(s) to {size_key}.")


def handle_pdf_nup(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Arrange 2-up, 4-up, or booklet sheets for economical printing."""
    import pymupdf as fitz

    src_path = files[0]
    password = opts.get("password", "")
    layout = str(opts.get("pages_per_sheet", "2"))
    margin = max(0.0, opt_float(opts, "margin_pt", 16.0))

    src = fitz.open(src_path)
    if src.is_encrypted:
        if not password or not src.authenticate(password):
            src.close()
            raise ToolError("This PDF has a password.", "Enter the password to continue.", code="password_required")

    dst = fitz.open()
    try:
        total = src.page_count
        if layout == "booklet":
            # Pad to multiple of 4 and reorder for saddle-stitch 2-up landscape A4
            padded = total + ((4 - total % 4) % 4)
            order: List[int] = []
            lo, hi = 0, padded - 1
            flip = False
            while lo < hi:
                if not flip:
                    order.extend([hi, lo])
                else:
                    order.extend([lo, hi])
                lo += 1
                hi -= 1
                flip = not flip
            sw, sh = 841.89, 595.28
            for s_idx in range(0, len(order), 2):
                ctx.progress(int(((s_idx + 2) / len(order)) * 90), "Building booklet sheets...")
                page = dst.new_page(width=sw, height=sh)
                left_r = fitz.Rect(margin, margin, sw / 2 - margin / 2, sh - margin)
                right_r = fitz.Rect(sw / 2 + margin / 2, margin, sw - margin, sh - margin)
                for slot, p_idx in zip((left_r, right_r), order[s_idx : s_idx + 2]):
                    if p_idx < total:
                        page.show_pdf_page(slot, src, p_idx, keep_proportion=True)
            label = "booklet"
        elif layout == "4":
            sw, sh = 595.28, 841.89
            cols, rows = 2, 2
            cw = (sw - margin * (cols + 1)) / cols
            ch = (sh - margin * (rows + 1)) / rows
            for start in range(0, total, 4):
                ctx.progress(int(((start + 4) / max(total, 1)) * 90), "Laying out 4-up sheet...")
                page = dst.new_page(width=sw, height=sh)
                for offset in range(4):
                    if start + offset >= total:
                        break
                    r, c = divmod(offset, cols)
                    rect = fitz.Rect(
                        margin + c * (cw + margin),
                        margin + r * (ch + margin),
                        margin + c * (cw + margin) + cw,
                        margin + r * (ch + margin) + ch,
                    )
                    page.show_pdf_page(rect, src, start + offset, keep_proportion=True)
            label = "4up"
        else:  # 2-up landscape
            sw, sh = 841.89, 595.28
            for start in range(0, total, 2):
                ctx.progress(int(((start + 2) / max(total, 1)) * 90), "Laying out 2-up sheet...")
                page = dst.new_page(width=sw, height=sh)
                left_r = fitz.Rect(margin, margin, sw / 2 - margin / 2, sh - margin)
                right_r = fitz.Rect(sw / 2 + margin / 2, margin, sw - margin, sh - margin)
                page.show_pdf_page(left_r, src, start, keep_proportion=True)
                if start + 1 < total:
                    page.show_pdf_page(right_r, src, start + 1, keep_proportion=True)
            label = "2up"

        out = ctx.work_dir / f"{src_path.stem}_{label}.pdf"
        dst.save(out, garbage=3, deflate=True)
        sheets = dst.page_count
    finally:
        src.close()
        dst.close()
    return ToolResult(output_paths=[out], summary=f"Arranged {total} pages into {sheets} {label} sheet(s).")


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="pdf_merge",
        name="Merge PDF",
        group="Organize",
        description="Join multiple PDF files into one document in your chosen order.",
        action_label="Merge PDFs",
        accepted_exts=(".pdf",),
        min_files=2,
        max_files=0,
        required_python=("pikepdf",),
        handler=handle_pdf_merge,
    ),
    ToolSpec(
        id="pdf_split",
        name="Split PDF",
        group="Organize",
        description="Split by page ranges, every N pages, max file size (MB), or bookmarks.",
        action_label="Split PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "mode",
                "Split method",
                "select",
                default="ranges",
                choices=[
                    {"value": "ranges", "label": "Page ranges (or every page if blank)"},
                    {"value": "every_n", "label": "Every N pages"},
                    {"value": "by_size", "label": "By target size (MB per chunk)"},
                    {"value": "bookmarks", "label": "By top-level bookmarks"},
                ],
            ),
            ToolOption("ranges", "Page ranges", "text", placeholder="e.g. 1-3, 4-6, 7", show_when={"mode": ["ranges"]}),
            ToolOption("every_n", "Pages per file", "number", default=2, min_val=1, max_val=500, show_when={"mode": ["every_n"]}),
            ToolOption("max_mb", "Max MB per chunk", "number", default=5, min_val=0.2, max_val=200, step=0.5, show_when={"mode": ["by_size"]}),
        ],
        required_python=("pikepdf",),
        handler=handle_pdf_split,
    ),
    ToolSpec(
        id="pdf_organize",
        name="Organize PDF pages",
        group="Organize",
        description="Visually reorder, rotate, duplicate, or delete individual pages.",
        action_label="Save organized PDF",
        accepted_exts=(".pdf",),
        ui_mode="organize_pdf",
        options=[
            ToolOption("page_plan", "Page order (auto-filled visually)", "text", placeholder="e.g. 2,1,3"),
        ],
        required_python=("pikepdf", "fitz"),
        handler=handle_pdf_organize,
    ),
    ToolSpec(
        id="pdf_remove_pages",
        name="Remove PDF pages",
        group="Organize",
        description="Delete specific pages or ranges from a PDF.",
        action_label="Remove pages",
        accepted_exts=(".pdf",),
        options=[ToolOption("pages", "Pages to remove", "text", placeholder="e.g. 1, 4-6")],
        required_python=("pikepdf",),
        handler=handle_pdf_remove_pages,
    ),
    ToolSpec(
        id="pdf_extract_pages",
        name="Extract PDF pages",
        group="Organize",
        description="Save selected pages into a brand new PDF.",
        action_label="Extract pages",
        accepted_exts=(".pdf",),
        options=[ToolOption("pages", "Pages to extract", "text", placeholder="e.g. 1-3, 8")],
        required_python=("pikepdf",),
        handler=handle_pdf_extract_pages,
    ),
    ToolSpec(
        id="pdf_rotate",
        name="Rotate PDF",
        group="Organize",
        description="Rotate all or selected pages by 90°, 180°, or 270°.",
        action_label="Rotate PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "angle",
                "Rotation",
                "select",
                default="90",
                choices=[
                    {"value": "90", "label": "90° clockwise"},
                    {"value": "180", "label": "180°"},
                    {"value": "270", "label": "90° counter-clockwise"},
                ],
            ),
            ToolOption("pages", "Pages (leave blank for all)", "text", placeholder="e.g. 1, 3-5"),
        ],
        required_python=("pikepdf",),
        handler=handle_pdf_rotate,
    ),
    ToolSpec(
        id="pdf_normalize",
        name="Normalize PDF page sizes",
        group="Organize",
        description="Scale mixed page sizes (photos, Letter, A4) onto one uniform paper size.",
        action_label="Normalize pages",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "page_size",
                "Target paper size",
                "select",
                default="A4",
                choices=[
                    {"value": "A4", "label": "A4"},
                    {"value": "LETTER", "label": "US Letter"},
                    {"value": "LEGAL", "label": "US Legal"},
                    {"value": "A3", "label": "A3"},
                ],
            ),
            ToolOption(
                "orientation",
                "Orientation",
                "select",
                default="auto",
                choices=[
                    {"value": "auto", "label": "Match each page"},
                    {"value": "portrait", "label": "Force portrait"},
                    {"value": "landscape", "label": "Force landscape"},
                ],
            ),
        ],
        required_python=("fitz",),
        handler=handle_pdf_normalize,
    ),
    ToolSpec(
        id="pdf_nup",
        name="N-up & Booklet PDF",
        group="Organize",
        description="Place 2 or 4 pages per sheet, or reorder for double-sided booklet printing.",
        action_label="Create layout PDF",
        accepted_exts=(".pdf",),
        options=[
            ToolOption(
                "pages_per_sheet",
                "Layout",
                "select",
                default="2",
                choices=[
                    {"value": "2", "label": "2 pages per sheet (landscape)"},
                    {"value": "4", "label": "4 pages per sheet (2×2 grid)"},
                    {"value": "booklet", "label": "Booklet (saddle-stitch 2-up)"},
                ],
            ),
            ToolOption("margin_pt", "Margin (pt)", "number", default=16, min_val=0, max_val=72),
        ],
        required_python=("fitz",),
        handler=handle_pdf_nup,
    ),
]
