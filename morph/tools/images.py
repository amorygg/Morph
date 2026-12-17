"""Image conversion, compression, resize/ID presets, favicon packs, metadata removal, rembg, upscale."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import find_binary, has_python_module
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec, human_size, opt_float, opt_int


def _flatten_to_rgb(im, bg_color: str = "#FFFFFF"):
    """Safely convert RGBA/LA/palette/CMYK images to RGB, compositing transparency onto bg_color."""
    from PIL import Image, ImageColor

    if im.mode == "RGB":
        return im
    if im.mode == "P":
        im = im.convert("RGBA" if "transparency" in im.info else "RGB")
    if im.mode in ("RGBA", "LA"):
        rgb_bg = ImageColor.getrgb(bg_color or "#FFFFFF")[:3]
        bg = Image.new("RGB", im.size, rgb_bg)
        rgba = im.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    return im.convert("RGB")


def _open_fitz_checked(path: Path, password: str = ""):
    import pymupdf as fitz

    doc = fitz.open(path)
    if doc.is_encrypted:
        if not password or not doc.authenticate(password):
            doc.close()
            raise ToolError(
                f"'{path.name}' is password-protected.",
                "Enter the PDF password to continue.",
                code="password_required",
            )
    return doc


def _register_heif() -> None:
    if has_python_module("pillow_heif"):
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
        except Exception:
            pass


def _open_image(path: Path):
    from PIL import Image, ImageOps

    _register_heif()
    im = Image.open(path)
    return ImageOps.exif_transpose(im)


def handle_image_convert(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    from PIL import Image

    target = str(opts.get("target_format", "webp")).lower().lstrip(".")
    quality = max(10, min(100, int(opts.get("quality", 85) or 85)))
    outputs: List[Path] = []

    fmt_map = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP", "bmp": "BMP", "tiff": "TIFF", "avif": "AVIF"}
    pil_fmt = fmt_map.get(target, target.upper())

    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Converting {f.name} to {target.upper()}...")
        im = _open_image(f)
        if pil_fmt in ("JPEG", "BMP"):
            im = _flatten_to_rgb(im, "#FFFFFF")
        elif im.mode == "CMYK" and pil_fmt != "TIFF":
            im = im.convert("RGB")
        elif im.mode == "P" and pil_fmt in ("WEBP", "AVIF"):
            im = im.convert("RGBA" if "transparency" in im.info else "RGB")

        out = ctx.work_dir / f"{f.stem}.{target}"
        save_kwargs: Dict[str, Any] = {}
        if pil_fmt in ("JPEG", "WEBP", "AVIF"):
            save_kwargs["quality"] = quality
            if pil_fmt == "JPEG":
                save_kwargs["optimize"] = True
        elif pil_fmt == "PNG":
            save_kwargs["optimize"] = True
        im.save(out, format=pil_fmt, **save_kwargs)
        outputs.append(out)

    return ToolResult(output_paths=outputs, summary=f"Converted {len(outputs)} image(s) to {target.upper()}.")


def handle_image_compress(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    from PIL import Image

    quality = max(10, min(98, int(opts.get("quality", 76) or 76)))
    target_kb = float(opts.get("target_kb", 0) or 0)
    pngquant = find_binary("pngquant")
    oxipng = find_binary("oxipng")
    outputs: List[Path] = []

    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Compressing {f.name}...")
        im = _open_image(f)
        ext = f.suffix.lower()
        out = ctx.work_dir / f"{f.stem}_compressed{ext if ext in ('.jpg', '.jpeg', '.png', '.webp') else '.jpg'}"

        if target_kb > 0:
            target_bytes = int(target_kb * 1024)
            work = im.convert("RGB") if ext in (".jpg", ".jpeg") else im
            fmt = "WEBP" if ext == ".webp" else "JPEG"
            if fmt == "JPEG":
                out = ctx.work_dir / f"{f.stem}_compressed.jpg"
                if work.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", work.size, (255, 255, 255))
                    work = work.convert("RGBA")
                    bg.paste(work, mask=work.split()[-1])
                    work = bg
                elif work.mode != "RGB":
                    work = work.convert("RGB")

            # Binary search quality, then downscale if still over target
            best_bytes = None
            scale = 1.0
            for _ in range(4):
                scaled = work if scale == 1.0 else work.resize(
                    (max(64, int(work.width * scale)), max(64, int(work.height * scale))),
                    Image.Resampling.LANCZOS,
                )
                lo, hi = 18, 92
                hit = None
                while lo <= hi:
                    mid = (lo + hi) // 2
                    buf = io.BytesIO()
                    scaled.save(buf, format=fmt, quality=mid, optimize=True)
                    raw = buf.getvalue()
                    if len(raw) <= target_bytes:
                        hit = raw
                        lo = mid + 1
                    else:
                        hi = mid - 1
                if hit is not None:
                    best_bytes = hit
                    break
                buf = io.BytesIO()
                scaled.save(buf, format=fmt, quality=20, optimize=True)
                best_bytes = buf.getvalue()
                scale *= 0.78
            out.write_bytes(best_bytes or f.read_bytes())
        elif ext == ".png":
            im.save(out, format="PNG", optimize=True)
            if pngquant:
                q_out = ctx.work_dir / f"{f.stem}_pq.png"
                code, _, _ = ctx.run_subprocess(
                    [pngquant, "--force", f"--quality={max(20, quality-20)}-{min(98, quality+5)}", "--output", str(q_out), str(out)]
                )
                if code == 0 and q_out.exists() and q_out.stat().st_size < out.stat().st_size:
                    q_out.replace(out)
                else:
                    q_out.unlink(missing_ok=True)
            if oxipng:
                ctx.run_subprocess([oxipng, "-o", "3", "--quiet", str(out)])
        elif ext == ".webp":
            im.save(out, format="WEBP", quality=quality, method=5)
        else:
            if im.mode != "RGB":
                im = im.convert("RGB")
            im.save(out, format="JPEG", quality=quality, optimize=True, progressive=True)

        outputs.append(out)

    note = f" (target <= {int(target_kb)} KB)" if target_kb > 0 else f" (quality {quality})"
    return ToolResult(output_paths=outputs, summary=f"Compressed {len(outputs)} image(s){note}.")


def handle_image_resize(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Resize, crop, or pad images — includes ID photo (3x4 cm, 4x6 cm, 2x2 in) & social aspect presets."""
    from PIL import Image, ImageFilter, ImageOps

    preset = str(opts.get("preset", "custom"))
    mode = str(opts.get("mode", "fit"))  # fit, crop, pad_solid, pad_blur
    width = int(opts.get("width", 1920) or 0)
    height = int(opts.get("height", 0) or 0)
    bg_hex = str(opts.get("pad_color", "#FFFFFF")) or "#FFFFFF"

    presets = {
        "max_1920": (1920, 1920),
        "max_1280": (1280, 1280),
        "id_3x4": (354, 472),   # 3x4 cm at 300 DPI
        "id_4x6": (472, 709),   # 4x6 cm at 300 DPI
        "id_2x2": (600, 600),   # 2x2 in at 300 DPI
        "sq_1080": (1080, 1080),
        "hd_16x9": (1920, 1080),
        "story_9x16": (1080, 1920),
    }
    if preset in presets:
        width, height = presets[preset]

    outputs: List[Path] = []
    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Resizing {f.name}...")
        im = _open_image(f)
        tw, th = width, height
        if tw <= 0 and th <= 0:
            raise ToolError("Enter at least a width or height.", "Or pick one of the size presets.")
        if tw <= 0:
            tw = int(round(im.width * (th / im.height)))
        if th <= 0:
            th = int(round(im.height * (tw / im.width)))

        if mode == "crop":
            res = ImageOps.fit(im, (tw, th), method=Image.Resampling.LANCZOS)
        elif mode == "pad_blur":
            bg = ImageOps.fit(im.convert("RGB"), (tw, th), method=Image.Resampling.LANCZOS).filter(
                ImageFilter.GaussianBlur(radius=24)
            )
            fg = ImageOps.contain(im, (tw, th), method=Image.Resampling.LANCZOS)
            offset = ((tw - fg.width) // 2, (th - fg.height) // 2)
            bg.paste(fg, offset, fg.split()[-1] if fg.mode in ("RGBA", "LA") else None)
            res = bg
        elif mode == "pad_solid":
            res = ImageOps.pad(im.convert("RGB"), (tw, th), method=Image.Resampling.LANCZOS, color=bg_hex)
        else:  # fit inside box keeping aspect ratio
            res = ImageOps.contain(im, (tw, th), method=Image.Resampling.LANCZOS)

        ext = f.suffix.lower() if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") else ".png"
        out = ctx.work_dir / f"{f.stem}_{res.width}x{res.height}{ext}"
        if ext in (".jpg", ".jpeg") and res.mode != "RGB":
            res = res.convert("RGB")
        res.save(out, quality=92 if ext in (".jpg", ".jpeg", ".webp") else None)
        outputs.append(out)

    return ToolResult(output_paths=outputs, summary=f"Resized {len(outputs)} image(s) ({preset}, {mode}).")


def handle_favicon_pack(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    from PIL import Image, ImageOps

    src = files[0]
    im = _open_image(src).convert("RGBA")
    square = ImageOps.fit(im, (512, 512), method=Image.Resampling.LANCZOS)

    outputs: List[Path] = []
    # Multi-size favicon.ico
    ico_path = ctx.work_dir / "favicon.ico"
    square.save(ico_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])
    outputs.append(ico_path)

    for name, sz in [
        ("favicon-16x16.png", 16),
        ("favicon-32x32.png", 32),
        ("apple-touch-icon.png", 180),
        ("android-chrome-192x192.png", 192),
        ("android-chrome-512x512.png", 512),
    ]:
        p = ctx.work_dir / name
        square.resize((sz, sz), Image.Resampling.LANCZOS).save(p, format="PNG", optimize=True)
        outputs.append(p)

    return ToolResult(output_paths=outputs, summary="Generated favicon.ico + 5 standard PNG app icons.")


def handle_remove_metadata(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Strip GPS/EXIF/document metadata natively (Pillow/pikepdf) or via ExifTool for all formats."""
    exiftool = find_binary("exiftool")
    outputs: List[Path] = []

    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Scrubbing metadata from {f.name}...")
        ext = f.suffix.lower()
        out = ctx.work_dir / f"{f.stem}_clean{ext}"

        if exiftool:
            out.write_bytes(f.read_bytes())
            code, _, _ = ctx.run_subprocess([exiftool, "-all=", "-overwrite_original", str(out)])
            if code == 0:
                outputs.append(out)
                continue

        if ext == ".pdf":
            import pikepdf

            with pikepdf.open(f) as pdf:
                for k in list(pdf.docinfo.keys()):
                    del pdf.docinfo[k]
                with pdf.open_metadata() as xmp:
                    for k in list(xmp.keys()):
                        del xmp[k]
                pdf.save(out)
            outputs.append(out)
        elif ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif", ".heic", ".heif"):
            from PIL import Image

            im = _open_image(f)
            # Preserve palette PNG colors and convert CMYK/HEIC cleanly before stripping metadata
            if im.mode == "P":
                im = im.convert("RGBA" if "transparency" in im.info else "RGB")
            elif im.mode == "CMYK" and ext not in (".tiff", ".tif"):
                im = im.convert("RGB")

            if ext in (".heic", ".heif"):
                out = ctx.work_dir / f"{f.stem}_clean.jpg"
                clean = _flatten_to_rgb(im, "#FFFFFF")
                out_clean = Image.new("RGB", clean.size)
                pixels = clean.get_flattened_data() if hasattr(clean, "get_flattened_data") else clean.getdata()
                out_clean.putdata(list(pixels))
                out_clean.save(out, format="JPEG", quality=95, optimize=True)
            else:
                if ext in (".jpg", ".jpeg", ".bmp"):
                    im = _flatten_to_rgb(im, "#FFFFFF")
                clean = Image.new(im.mode, im.size)
                pixels = im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()
                clean.putdata(list(pixels))
                save_kw = {"quality": 95, "optimize": True} if ext in (".jpg", ".jpeg", ".webp") else {"optimize": True}
                clean.save(out, **save_kw)
            outputs.append(out)
        else:
            raise ToolError(
                f"ExifTool is needed to strip metadata from '{ext}' files.",
                "Install ExifTool: winget install OliverBetz.ExifTool",
            )

    return ToolResult(output_paths=outputs, summary=f"Stripped metadata from {len(outputs)} file(s).")


def handle_remove_bg(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    if not has_python_module("rembg"):
        raise ToolError("rembg is not installed.", "Run: pip install rembg[cpu]")
    from rembg import remove

    outputs: List[Path] = []
    for i, f in enumerate(files):
        ctx.progress(int(((i + 0.3) / len(files)) * 90), f"Removing background from {f.name}...")
        out = ctx.work_dir / f"{f.stem}_nobg.png"
        out.write_bytes(remove(f.read_bytes()))
        outputs.append(out)
    return ToolResult(output_paths=outputs, summary=f"Removed background from {len(outputs)} image(s).")


def handle_upscale_image(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    exe = find_binary("realesrgan")
    scale = int(opts.get("scale", 2) or 2)
    outputs: List[Path] = []

    if exe:
        for i, f in enumerate(files):
            ctx.progress(int(((i + 0.3) / len(files)) * 90), f"Upscaling {f.name} ({scale}x via Vulkan)...")
            out = ctx.work_dir / f"{f.stem}_{scale}x.png"
            code, _, err = ctx.run_subprocess([exe, "-i", str(f), "-o", str(out), "-s", str(scale)])
            if code != 0 or not out.exists():
                raise ToolError("Real-ESRGAN upscaling failed.", err[-300:])
            outputs.append(out)
        return ToolResult(output_paths=outputs, summary=f"Upscaled {len(outputs)} image(s) {scale}x via Real-ESRGAN.")

    # Clean high-quality Lanczos + subtle unsharp fallback if Vulkan binary isn't installed yet
    from PIL import Image, ImageFilter

    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Enlarging {f.name} ({scale}x Lanczos)...")
        im = _open_image(f)
        enlarged = im.resize((im.width * scale, im.height * scale), Image.Resampling.LANCZOS)
        enlarged = enlarged.filter(ImageFilter.UnsharpMask(radius=1.2, percent=110, threshold=3))
        out = ctx.work_dir / f"{f.stem}_{scale}x.png"
        enlarged.save(out, format="PNG", optimize=True)
        outputs.append(out)
    return ToolResult(
        output_paths=outputs,
        summary=f"Enlarged {len(outputs)} image(s) {scale}x (Lanczos; install realesrgan-ncnn-vulkan for neural upscaling).",
    )


def _load_font(size: int):
    from PIL import ImageFont

    for candidate in (
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=max(12, size))
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=max(12, size))
    except TypeError:
        return ImageFont.load_default()


def _hex_to_rgba(hex_color: str, alpha: int) -> tuple[int, int, int, int]:
    h = (hex_color or "#B3261E").lstrip("#")
    if len(h) != 6:
        return (179, 38, 30, alpha)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def _stamp_text_on_image(im, text: str, opacity: float, color_hex: str, style: str = "tiled"):
    from PIL import Image, ImageDraw

    base = im.convert("RGBA")
    w, h = base.size
    alpha = max(25, min(255, int(opacity * 255)))
    rgba = _hex_to_rgba(color_hex, alpha)

    if style == "corner":
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        fsize = max(16, int(min(w, h) * 0.045))
        font = _load_font(fsize)
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        margin = max(16, int(min(w, h) * 0.03))
        draw.text((w - tw - margin, h - th - margin), text, font=font, fill=rgba)
        return Image.alpha_composite(base, overlay)

    # Diagonal single or tiled pattern on oversized canvas then rotated cleanly
    diag = int((w * w + h * h) ** 0.5)
    canvas = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    fsize = max(16, int(min(w, h) * (0.048 if style == "tiled" else 0.065)))
    font = _load_font(fsize)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])

    if style == "single":
        draw.text(((diag - tw) // 2, (diag - th) // 2), text, font=font, fill=rgba)
    else:
        step_x = int(tw + max(60, w * 0.14))
        step_y = int(th + max(64, h * 0.16))
        for row_idx, y in enumerate(range(-th, diag + step_y, step_y)):
            x_offset = (step_x // 2) if (row_idx % 2 == 1) else 0
            for x in range(-tw - x_offset, diag + step_x, step_x):
                draw.text((x, y), text, font=font, fill=rgba)

    rotated = canvas.rotate(32, resample=Image.Resampling.BICUBIC)
    left = (diag - w) // 2
    top = (diag - h) // 2
    cropped = rotated.crop((left, top, left + w, top + h))
    return Image.alpha_composite(base, cropped)


def handle_id_safe_watermark(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Stamp anti-misuse verification watermark on ID/KTP photos or PDFs and strip hidden metadata."""
    import datetime
    import pymupdf as fitz
    from PIL import Image

    password = str(opts.get("password", ""))
    purpose = str(opts.get("purpose", "VERIFICATION")).strip().upper() or "VERIFICATION"
    date_str = str(opts.get("date_label", "")).strip() or datetime.date.today().strftime("%d %b %Y").upper()
    opacity = max(0.1, min(0.85, opt_float(opts, "opacity", 0.32)))
    color = str(opts.get("color", "#B3261E")) or "#B3261E"
    style = str(opts.get("style", "tiled"))
    stamp_text = f"FOR {purpose} ONLY · {date_str}"

    outputs: List[Path] = []
    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Protecting {f.name}...")
        ext = f.suffix.lower()
        if ext == ".pdf":
            doc = _open_fitz_checked(f, password)
            try:
                dst = fitz.open()
                for pno in range(doc.page_count):
                    page = doc[pno]
                    pix = page.get_pixmap(dpi=160)
                    im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    stamped = _stamp_text_on_image(im, stamp_text, opacity, color, style=style).convert("RGB")
                    buf = io.BytesIO()
                    stamped.save(buf, format="JPEG", quality=90, optimize=True)
                    np = dst.new_page(width=page.rect.width, height=page.rect.height)
                    np.insert_image(np.rect, stream=buf.getvalue())
                out = ctx.work_dir / f"{f.stem}_safe.pdf"
                dst.save(out, garbage=4, deflate=True)
                dst.close()
                outputs.append(out)
            finally:
                doc.close()
        else:
            im = _open_image(f)
            stamped = _stamp_text_on_image(im, stamp_text, opacity, color, style=style)
            out_ext = ".png" if ext == ".png" else ".jpg"
            out = ctx.work_dir / f"{f.stem}_safe{out_ext}"
            if out_ext == ".jpg":
                _flatten_to_rgb(stamped, "#FFFFFF").save(out, format="JPEG", quality=92, optimize=True)
            else:
                stamped.save(out, format="PNG", optimize=True)
            outputs.append(out)

    return ToolResult(output_paths=outputs, summary=f'Stamped "{stamp_text}" and stripped metadata.')


def handle_image_watermark(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    text = str(opts.get("text", "CONFIDENTIAL")).strip()
    if not text:
        raise ToolError("Enter watermark text.", "Type the text you want stamped onto the image.")
    opacity = max(0.08, min(1.0, float(opts.get("opacity", 0.35) or 0.35)))
    color = str(opts.get("color", "#1C2738")) or "#1C2738"
    style = str(opts.get("style", "corner"))
    outputs: List[Path] = []

    for i, f in enumerate(files):
        ctx.progress(int(((i + 1) / len(files)) * 90), f"Watermarking {f.name}...")
        im = _open_image(f)
        stamped = _stamp_text_on_image(im, text, opacity, color, style=style)
        out_ext = f.suffix.lower() if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") else ".png"
        out = ctx.work_dir / f"{f.stem}_watermarked{out_ext}"
        if out_ext in (".jpg", ".jpeg"):
            stamped.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
        else:
            stamped.save(out, optimize=True)
        outputs.append(out)
    return ToolResult(output_paths=outputs, summary=f"Watermarked {len(outputs)} image(s).")


def handle_image_stitch(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Stitch multiple images or all pages of a PDF into one continuous vertical/horizontal image."""
    from PIL import Image

    password = str(opts.get("password", ""))
    direction = str(opts.get("direction", "vertical"))
    gap = max(0, min(120, opt_int(opts, "gap", 0)))
    bg_hex = str(opts.get("bg_color", "#FFFFFF")) or "#FFFFFF"
    out_fmt = str(opts.get("format", "png")).lower()
    dpi = opt_int(opts, "dpi", 140)
    ext = "jpg" if out_fmt in ("jpg", "jpeg") else "png"

    frames: List[Image.Image] = []
    for idx, f in enumerate(files):
        ctx.progress(int(((idx + 1) / len(files)) * 55), f"Loading {f.name}...")
        if f.suffix.lower() == ".pdf":
            doc = _open_fitz_checked(f, password)
            try:
                for pno in range(min(doc.page_count, 50)):
                    pix = doc[pno].get_pixmap(dpi=dpi)
                    frames.append(Image.frombytes("RGB", [pix.width, pix.height], pix.samples))
            finally:
                doc.close()
        else:
            frames.append(_flatten_to_rgb(_open_image(f), bg_hex))

    if not frames:
        raise ToolError("No images or PDF pages found to stitch.")

    ctx.progress(72, f"Stitching {len(frames)} frame(s) ({direction})...")
    max_jpg_dim = 65000
    scaled_note = ""

    if direction == "horizontal":
        target_h = max(im.height for im in frames)
        scaled = [
            im if im.height == target_h else im.resize((max(1, int(round(im.width * target_h / im.height))), target_h), Image.Resampling.LANCZOS)
            for im in frames
        ]
        total_w = sum(im.width for im in scaled) + gap * (len(scaled) - 1)
        if ext == "jpg" and max(total_w, target_h) > max_jpg_dim:
            factor = max_jpg_dim / float(max(total_w, target_h))
            target_h = max(1, int(target_h * factor))
            gap = int(gap * factor)
            scaled = [im.resize((max(1, int(im.width * factor)), target_h), Image.Resampling.LANCZOS) for im in scaled]
            total_w = sum(im.width for im in scaled) + gap * (len(scaled) - 1)
            scaled_note = " (scaled to fit JPEG 65,000 px limit)"
        canvas = Image.new("RGB", (total_w, target_h), bg_hex)
        x = 0
        for im in scaled:
            canvas.paste(im, (x, 0))
            x += im.width + gap
    else:
        target_w = max(im.width for im in frames)
        scaled = [
            im if im.width == target_w else im.resize((target_w, max(1, int(round(im.height * target_w / im.width)))), Image.Resampling.LANCZOS)
            for im in frames
        ]
        total_h = sum(im.height for im in scaled) + gap * (len(scaled) - 1)
        if ext == "jpg" and max(target_w, total_h) > max_jpg_dim:
            factor = max_jpg_dim / float(max(target_w, total_h))
            target_w = max(1, int(target_w * factor))
            gap = int(gap * factor)
            scaled = [im.resize((target_w, max(1, int(im.height * factor))), Image.Resampling.LANCZOS) for im in scaled]
            total_h = sum(im.height for im in scaled) + gap * (len(scaled) - 1)
            scaled_note = " (scaled to fit JPEG 65,000 px limit)"
        canvas = Image.new("RGB", (target_w, total_h), bg_hex)
        y = 0
        for im in scaled:
            canvas.paste(im, (0, y))
            y += im.height + gap

    out = ctx.work_dir / f"stitched_{direction}.{ext}"
    if ext == "jpg":
        canvas.save(out, format="JPEG", quality=92, optimize=True)
    else:
        canvas.save(out, format="PNG", optimize=True)
    return ToolResult(
        output_paths=[out],
        summary=f"Stitched {len(frames)} image(s) into {canvas.width} × {canvas.height} px {ext.upper()}{scaled_note}.",
    )


def handle_image_collage(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Arrange 2 to 9 images into a clean uniform photo grid collage."""
    import math
    from PIL import Image, ImageOps

    if len(files) < 2:
        raise ToolError("Drop at least 2 images to make a collage.", "Select 2 to 9 photos.")
    cols_opt = str(opts.get("columns", "auto"))
    cell_px = max(200, min(1600, opt_int(opts, "cell_size", 640)))
    gap = max(0, min(80, opt_int(opts, "gap", 12)))
    bg_hex = str(opts.get("bg_color", "#FFFFFF")) or "#FFFFFF"

    selected = files[:9]
    cols = math.ceil(math.sqrt(len(selected))) if cols_opt == "auto" else max(1, min(4, int(cols_opt)))
    rows = math.ceil(len(selected) / cols)

    w = cols * cell_px + gap * (cols + 1)
    h = rows * cell_px + gap * (rows + 1)
    canvas = Image.new("RGB", (w, h), bg_hex)

    for idx, f in enumerate(selected):
        ctx.progress(int(((idx + 1) / len(selected)) * 90), f"Placing {f.name}...")
        im = ImageOps.fit(_flatten_to_rgb(_open_image(f), bg_hex), (cell_px, cell_px), method=Image.Resampling.LANCZOS)
        r, c = divmod(idx, cols)
        x = gap + c * (cell_px + gap)
        y = gap + r * (cell_px + gap)
        canvas.paste(im, (x, y))

    out = ctx.work_dir / f"collage_{cols}x{rows}.jpg"
    canvas.save(out, format="JPEG", quality=92, optimize=True)
    return ToolResult(output_paths=[out], summary=f"Created {cols}×{rows} photo collage ({w} × {h} px).")


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="image_convert",
        name="Image format converter",
        group="Convert",
        description="Convert between JPG, PNG, WebP, HEIC, AVIF, BMP, and TIFF.",
        action_label="Convert images",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif", ".bmp", ".tiff", ".tif"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption(
                "target_format",
                "Target format",
                "select",
                default="webp",
                choices=[
                    {"value": "jpg", "label": "JPG"},
                    {"value": "png", "label": "PNG"},
                    {"value": "webp", "label": "WebP"},
                    {"value": "avif", "label": "AVIF"},
                    {"value": "bmp", "label": "BMP"},
                    {"value": "tiff", "label": "TIFF"},
                ],
            ),
            ToolOption("quality", "Quality (JPG / WebP / AVIF)", "number", default=85, min_val=10, max_val=100),
        ],
        required_python=("PIL",),
        handler=handle_image_convert,
    ),
    ToolSpec(
        id="image_compress",
        name="Compress image",
        group="Compress",
        description="Shrink JPG, PNG, and WebP files by quality or to a specific target size (KB).",
        action_label="Compress images",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("quality", "Quality (10–98)", "number", default=76, min_val=10, max_val=98),
            ToolOption("target_kb", "Target size in KB (0 = use quality)", "number", default=0, min_val=0, max_val=20000),
        ],
        required_python=("PIL",),
        handler=handle_image_compress,
    ),
    ToolSpec(
        id="image_resize",
        name="Resize, crop & ID photo presets",
        group="Convert",
        description="Resize to exact dimensions, ID sizes (3×4 cm, 4×6 cm, 2×2 in), or pad to aspect ratio.",
        action_label="Resize images",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tiff"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption(
                "preset",
                "Size preset",
                "select",
                default="custom",
                choices=[
                    {"value": "custom", "label": "Custom width / height"},
                    {"value": "max_1920", "label": "Web large (max 1920 px)"},
                    {"value": "max_1280", "label": "Web medium (max 1280 px)"},
                    {"value": "id_3x4", "label": "ID Photo 3×4 cm (300 DPI)"},
                    {"value": "id_4x6", "label": "ID Photo 4×6 cm (300 DPI)"},
                    {"value": "id_2x2", "label": "Passport 2×2 in (300 DPI)"},
                    {"value": "sq_1080", "label": "Square 1:1 (1080×1080)"},
                    {"value": "hd_16x9", "label": "Widescreen 16:9 (1920×1080)"},
                    {"value": "story_9x16", "label": "Vertical 9:16 (1080×1920)"},
                ],
            ),
            ToolOption(
                "mode",
                "Fit mode",
                "select",
                default="fit",
                choices=[
                    {"value": "fit", "label": "Fit inside (keep aspect ratio)"},
                    {"value": "crop", "label": "Fill & center-crop"},
                    {"value": "pad_solid", "label": "Pad with solid border"},
                    {"value": "pad_blur", "label": "Pad with blurred background"},
                ],
            ),
            ToolOption("width", "Custom width (px)", "number", default=1920, min_val=0, max_val=12000, show_when={"preset": ["custom"]}),
            ToolOption("height", "Custom height (px, 0 = auto)", "number", default=0, min_val=0, max_val=12000, show_when={"preset": ["custom"]}),
            ToolOption("pad_color", "Pad border color", "color", default="#FFFFFF", show_when={"mode": ["pad_solid"]}),
        ],
        required_python=("PIL",),
        handler=handle_image_resize,
    ),
    ToolSpec(
        id="favicon_pack",
        name="Favicon & app icon pack",
        group="Utilities",
        description="Generate favicon.ico plus standard 16–512 px PNG icons from one image.",
        action_label="Generate icon pack",
        accepted_exts=(".png", ".jpg", ".jpeg", ".webp", ".bmp"),
        required_python=("PIL",),
        handler=handle_favicon_pack,
    ),
    ToolSpec(
        id="remove_metadata",
        name="Remove metadata (EXIF / GPS / PDF)",
        group="Security",
        description="Strip GPS coordinates, camera info, and author metadata cleanly before sharing.",
        action_label="Strip metadata",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tiff", ".tif", ".pdf", ".mp4", ".mov", ".mp3"),
        min_files=1,
        max_files=0,
        required_python=("PIL",),
        handler=handle_remove_metadata,
    ),
    ToolSpec(
        id="remove_bg",
        name="Remove background",
        group="Edit",
        description="Cut out the subject of a photo onto a transparent PNG (requires optional rembg).",
        action_label="Remove background",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp"),
        min_files=1,
        max_files=0,
        required_python=("rembg",),
        handler=handle_remove_bg,
    ),
    ToolSpec(
        id="upscale_image",
        name="Upscale image",
        group="Edit",
        description="Enlarge small images 2× or 4× (uses realesrgan-ncnn-vulkan if installed, else sharp Lanczos).",
        action_label="Upscale image",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".bmp"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("scale", "Scale factor", "select", default="2", choices=[{"value": "2", "label": "2×"}, {"value": "4", "label": "4×"}])
        ],
        required_python=("PIL",),
        handler=handle_upscale_image,
    ),
    ToolSpec(
        id="id_safe_watermark",
        name="ID / KTP Safe Watermark",
        group="Security",
        description="Stamp anti-misuse verification text & date onto ID/KTP scans or PDFs and strip GPS/EXIF metadata.",
        action_label="Protect ID document",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".pdf"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("purpose", "Purpose (e.g. BANK VERIFICATION, RENTAL)", "text", default="VERIFICATION"),
            ToolOption("date_label", "Date label (leave blank for today)", "text", placeholder="e.g. 18 DEC 2026"),
            ToolOption(
                "style",
                "Watermark pattern",
                "select",
                default="tiled",
                choices=[
                    {"value": "tiled", "label": "Repeated diagonal pattern (safest)"},
                    {"value": "single", "label": "Single diagonal band"},
                ],
            ),
            ToolOption("opacity", "Opacity (0.1 – 0.85)", "number", default=0.32, min_val=0.1, max_val=0.85, step=0.05),
            ToolOption("color", "Text color", "color", default="#B3261E"),
        ],
        required_python=("PIL", "fitz"),
        handler=handle_id_safe_watermark,
    ),
    ToolSpec(
        id="image_watermark",
        name="Watermark image",
        group="Edit",
        description="Stamp custom text across photos (corner, center diagonal, or tiled).",
        action_label="Watermark images",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("text", "Watermark text", "text", default="CONFIDENTIAL"),
            ToolOption(
                "style",
                "Placement",
                "select",
                default="corner",
                choices=[
                    {"value": "corner", "label": "Bottom-right corner"},
                    {"value": "single", "label": "Center diagonal"},
                    {"value": "tiled", "label": "Tiled diagonal"},
                ],
            ),
            ToolOption("opacity", "Opacity (0.1 – 1.0)", "number", default=0.35, min_val=0.1, max_val=1.0, step=0.05),
            ToolOption("color", "Text color", "color", default="#1C2738"),
        ],
        required_python=("PIL",),
        handler=handle_image_watermark,
    ),
    ToolSpec(
        id="image_stitch",
        name="Stitch images / PDF to long image",
        group="Convert",
        description="Combine multiple screenshots or all pages of a PDF into one seamless scrolling image.",
        action_label="Stitch image",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp", ".pdf"),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("direction", "Direction", "select", default="vertical", choices=[{"value": "vertical", "label": "Vertical (top to bottom)"}, {"value": "horizontal", "label": "Horizontal (left to right)"}]),
            ToolOption("format", "Output format", "select", default="png", choices=[{"value": "png", "label": "PNG (crisp text)"}, {"value": "jpg", "label": "JPG (smaller)"}]),
            ToolOption("gap", "Gap between items (px)", "number", default=0, min_val=0, max_val=120),
            ToolOption("bg_color", "Gap background color", "color", default="#FFFFFF"),
        ],
        required_python=("PIL", "fitz"),
        handler=handle_image_stitch,
    ),
    ToolSpec(
        id="image_collage",
        name="Photo collage grid",
        group="Edit",
        description="Arrange 2 to 9 images into a clean uniform grid collage.",
        action_label="Create collage",
        accepted_exts=(".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"),
        min_files=2,
        max_files=9,
        options=[
            ToolOption(
                "columns",
                "Grid columns",
                "select",
                default="auto",
                choices=[
                    {"value": "auto", "label": "Auto square grid"},
                    {"value": "2", "label": "2 columns"},
                    {"value": "3", "label": "3 columns"},
                    {"value": "4", "label": "4 columns"},
                ],
            ),
            ToolOption("cell_size", "Tile size (px)", "number", default=640, min_val=200, max_val=1600),
            ToolOption("gap", "Spacing (px)", "number", default=12, min_val=0, max_val=80),
            ToolOption("bg_color", "Background color", "color", default="#FFFFFF"),
        ],
        required_python=("PIL",),
        handler=handle_image_collage,
    ),
]
