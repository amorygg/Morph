"""Everyday utilities: ZIP/Unzip, Batch Rename, QR Code Maker (segno), File Checksum & Verifier."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import has_python_module
from morph.config import sanitize_filename
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec, opt_int, pack_zip

_INT_RE = re.compile(r"^-?(?:0|[1-9]\d{0,14})$")
_FLOAT_RE = re.compile(r"^-?(?:0|[1-9]\d{0,14})\.\d+$")


def handle_zip_pack(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    name = sanitize_filename(str(opts.get("archive_name", "archive")).strip() or "archive", fallback="archive.zip")
    if not name.lower().endswith(".zip"):
        name += ".zip"
    out = ctx.work_dir / name
    ctx.progress(45, f"Packing {len(files)} file(s) into {name}...")
    pack_zip(files, out)
    return ToolResult(output_paths=[out], summary=f"Packed {len(files)} file(s) into {name}.")


def handle_zip_extract(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    src = files[0]
    ext = src.suffix.lower()
    extract_dir = ctx.work_dir / "extracted"
    extract_dir.mkdir(exist_ok=True)
    outputs: List[Path] = []

    if ext == ".zip":
        if not zipfile.is_zipfile(src):
            raise ToolError("This file is not a valid ZIP archive.")
        with zipfile.ZipFile(src, "r") as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            for i, m in enumerate(members):
                ctx.progress(int(((i + 1) / max(len(members), 1)) * 90), f"Extracting {Path(m.filename).name}...")
                safe_name = Path(m.filename).name
                if not safe_name:
                    continue
                target = extract_dir / safe_name
                # Avoid overwriting duplicate basenames
                counter = 1
                while target.exists():
                    target = extract_dir / f"{Path(safe_name).stem}_{counter}{Path(safe_name).suffix}"
                    counter += 1
                target.write_bytes(zf.read(m.filename))
                outputs.append(target)
    elif ext == ".7z":
        if not has_python_module("py7zr"):
            raise ToolError("py7zr is needed for .7z extraction.", "Install with: pip install py7zr")
        import py7zr

        with py7zr.SevenZipFile(src, mode="r") as archive:
            archive.extractall(path=extract_dir)
        outputs = [p for p in extract_dir.rglob("*") if p.is_file()]
    else:
        raise ToolError("Drop a .zip or .7z archive.")

    listing = "\n".join(f"- {p.name}" for p in outputs[:100])
    return ToolResult(
        output_paths=outputs,
        summary=f"Extracted {len(outputs)} file(s).",
        preview_text=listing,
    )


def handle_batch_rename(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    prefix = sanitize_filename(str(opts.get("prefix", "file")).strip() or "file", fallback="file")
    start = max(0, opt_int(opts, "start_num", 1))
    pad = max(1, min(6, opt_int(opts, "padding", 2)))
    lowercase = bool(opts.get("lowercase_ext", True))

    outputs: List[Path] = []
    mapping_lines: List[str] = []
    for idx, f in enumerate(files):
        num = str(start + idx).zfill(pad)
        ext = f.suffix.lower() if lowercase else f.suffix
        new_name = f"{prefix}-{num}{ext}"
        dest = ctx.work_dir / new_name
        shutil.copy2(f, dest)
        outputs.append(dest)
        mapping_lines.append(f"{f.name}  ->  {new_name}")
        ctx.progress(int(((idx + 1) / len(files)) * 90), f"Renaming {f.name}...")

    return ToolResult(
        output_paths=outputs,
        summary=f"Renamed {len(outputs)} file(s) using pattern '{prefix}-{'0' * pad}'.",
        preview_text="\n".join(mapping_lines),
    )


def handle_qr_maker(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    import segno
    from segno import helpers

    kind = str(opts.get("kind", "text"))
    content = str(opts.get("content", "")).strip()
    fmt = str(opts.get("format", "png")).lower()
    scale = max(2, min(20, int(opts.get("scale", 8) or 8)))
    dark = str(opts.get("dark_color", "#1C2738")) or "#1C2738"

    if kind == "wifi":
        ssid = str(opts.get("wifi_ssid", "")).strip()
        pw = str(opts.get("wifi_password", "")).strip()
        sec = str(opts.get("wifi_security", "WPA"))
        if not ssid:
            raise ToolError("Enter a Wi-Fi network name (SSID).")
        qr = helpers.make_wifi(ssid=ssid, password=pw or None, security=None if sec == "nopass" else sec)
        stem = f"wifi_{ssid}"
    else:
        if not content:
            raise ToolError("Enter text or a URL for the QR code.")
        qr = segno.make(content, error="m")
        stem = "qrcode"

    safe_stem = "".join(c if c.isalnum() or c in "_-" else "_" for c in stem)[:32] or "qrcode"
    out = ctx.work_dir / f"{safe_stem}.{fmt}"
    qr.save(str(out), scale=scale, dark=dark, light="#FFFFFF", border=3)
    return ToolResult(output_paths=[out], summary=f"Generated {fmt.upper()} QR code.")


def handle_checksum(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    expected = str(opts.get("expected_hash", "")).strip().lower()
    lines: List[str] = []
    match_note = ""

    for idx, f in enumerate(files):
        ctx.progress(int(((idx + 1) / len(files)) * 90), f"Hashing {f.name}...")
        h_sha256 = hashlib.sha256()
        h_sha1 = hashlib.sha1()
        h_md5 = hashlib.md5()
        with f.open("rb") as fp:
            for chunk in iter(lambda: fp.read(65536), b""):
                h_sha256.update(chunk)
                h_sha1.update(chunk)
                h_md5.update(chunk)
        d256 = h_sha256.hexdigest()
        d1 = h_sha1.hexdigest()
        dmd5 = h_md5.hexdigest()
        lines.append(f"File:   {f.name}")
        lines.append(f"SHA256: {d256}")
        lines.append(f"SHA1:   {d1}")
        lines.append(f"MD5:    {dmd5}")
        if expected:
            matched = expected in (d256, d1, dmd5)
            status = "MATCH — integrity verified" if matched else "MISMATCH — hash does not match"
            lines.append(f"Verify: {status}")
            match_note = f" ({status})"
        lines.append("")

    report = "\n".join(lines).strip()
    out = ctx.work_dir / "checksums.txt"
    out.write_text(report, encoding="utf-8")
    return ToolResult(
        output_paths=[out],
        summary=f"Computed SHA-256, SHA-1, and MD5 for {len(files)} file(s){match_note}.",
        preview_text=report,
    )


def _stringify_cell(val: Any) -> Any:
    """Serialize nested dicts/lists as valid JSON strings; keep scalars intact."""
    if val is None:
        return ""
    if isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False)
    return val


def _write_excel_cell(ws, row_idx: int, col_idx: int, val: Any) -> None:
    """Write a cell cleanly: numeric strings become real numbers; all other strings are forced to text ('s') with no quote prefix."""
    v = _stringify_cell(val)
    if isinstance(v, (int, float, bool)):
        ws.cell(row=row_idx, column=col_idx, value=v)
        return
    if isinstance(v, str):
        s = v.strip()
        # Convert plain numbers (<= 15 digits, no leading zeros like phone/ID numbers) to true Excel numbers
        if s == v and _INT_RE.match(s):
            ws.cell(row=row_idx, column=col_idx, value=int(s))
            return
        if s == v and _FLOAT_RE.match(s):
            ws.cell(row=row_idx, column=col_idx, value=float(s))
            return
        cell = ws.cell(row=row_idx, column=col_idx, value=v)
        cell.data_type = "s"
        return
    ws.cell(row=row_idx, column=col_idx, value=v)


def _detect_csv_delimiter(sample: str) -> str:
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        first_line = sample.splitlines()[0] if sample else ""
        counts = {d: first_line.count(d) for d in (",", ";", "\t", "|")}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ","


def handle_data_convert(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Convert spreadsheets & structured data between XLSX, CSV, and JSON (or pretty-print/minify JSON)."""
    import openpyxl

    src = files[0]
    ext = src.suffix.lower()
    target = str(opts.get("target_format", "csv")).lower()

    rows: List[List[Any]] = []
    raw_json = None

    ctx.progress(25, f"Reading {src.name}...")
    if ext == ".xlsx":
        wb = openpyxl.load_workbook(str(src), data_only=True)
        ws = wb.active
        rows = [["" if cell is None else cell for cell in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
    elif ext == ".csv":
        text = src.read_text(encoding="utf-8-sig", errors="replace")
        delim = _detect_csv_delimiter(text[:8192])
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))
    elif ext == ".json":
        text = src.read_text(encoding="utf-8", errors="replace")
        try:
            raw_json = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ToolError(f"Invalid JSON at line {exc.lineno}, column {exc.colno}.", str(exc))
        if isinstance(raw_json, list) and raw_json and all(isinstance(item, dict) for item in raw_json):
            headers = list(dict.fromkeys(k for item in raw_json for k in item.keys()))
            rows = [headers] + [[_stringify_cell(item.get(h, "")) for h in headers] for item in raw_json]
        elif isinstance(raw_json, dict):
            rows = [["Key", "Value"]] + [[k, _stringify_cell(v)] for k, v in raw_json.items()]
        else:
            items = raw_json if isinstance(raw_json, list) else [raw_json]
            rows = [["Value"]] + [[_stringify_cell(item)] for item in items]
    else:
        raise ToolError("Unsupported data format.", "Drop an .xlsx, .csv, or .json file.")

    ctx.progress(70, f"Writing {target.upper()} output...")
    preview = None
    if target == "xlsx":
        out = ctx.work_dir / f"{src.stem}.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Data"
        for r_idx, r in enumerate(rows, 1):
            for c_idx, c_val in enumerate(r, 1):
                _write_excel_cell(ws, r_idx, c_idx, c_val)
        wb.save(str(out))
        summary = f"Converted to Excel workbook ({len(rows)} rows)."
    elif target == "csv":
        out = ctx.work_dir / f"{src.stem}.csv"
        with out.open("w", newline="", encoding="utf-8") as fp:
            writer = csv.writer(fp)
            for r in rows:
                writer.writerow([_stringify_cell(c) for c in r])
        preview = out.read_text(encoding="utf-8")[:5000]
        summary = f"Converted to CSV ({len(rows)} rows)."
    elif target in ("json_pretty", "json_min"):
        out = ctx.work_dir / f"{src.stem}.json"
        if raw_json is not None:
            payload = raw_json
        elif len(rows) >= 2:
            headers = [str(h or f"col_{i+1}") for i, h in enumerate(rows[0])]
            payload = [{headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))} for r in rows[1:]]
        else:
            payload = rows
        text_out = (
            json.dumps(payload, indent=2, ensure_ascii=False, default=str)
            if target == "json_pretty"
            else json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str)
        )
        out.write_text(text_out, encoding="utf-8")
        preview = text_out[:6000]
        summary = "Formatted JSON (pretty-printed)." if target == "json_pretty" else "Minified JSON."
    else:
        raise ToolError(f"Unknown target format: {target}")

    return ToolResult(output_paths=[out], summary=summary, preview_text=preview)


TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="zip_pack",
        name="ZIP files",
        group="Compress",
        description="Pack one or more files into a compressed .zip archive.",
        action_label="Create ZIP",
        accepted_exts=("*",),
        min_files=1,
        max_files=0,
        options=[ToolOption("archive_name", "Archive filename", "text", default="archive.zip")],
        handler=handle_zip_pack,
    ),
    ToolSpec(
        id="zip_extract",
        name="Unzip archive",
        group="Utilities",
        description="Extract files from a .zip (or .7z) archive.",
        action_label="Extract files",
        accepted_exts=(".zip", ".7z"),
        handler=handle_zip_extract,
    ),
    ToolSpec(
        id="batch_rename",
        name="Batch rename",
        group="Utilities",
        description="Rename multiple files cleanly with a prefix and sequential numbers.",
        action_label="Rename files",
        accepted_exts=("*",),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("prefix", "Name prefix", "text", default="document"),
            ToolOption("start_num", "Start number", "number", default=1, min_val=0, max_val=99999),
            ToolOption("padding", "Zero padding (digits)", "number", default=2, min_val=1, max_val=6),
            ToolOption("lowercase_ext", "Lowercase file extensions", "checkbox", default=True),
        ],
        handler=handle_batch_rename,
    ),
    ToolSpec(
        id="qr_maker",
        name="QR code maker",
        group="Utilities",
        description="Generate crisp PNG or SVG QR codes for links, text, or Wi-Fi credentials.",
        action_label="Generate QR code",
        accepted_exts=(),
        min_files=0,
        max_files=0,
        ui_mode="no_file",
        options=[
            ToolOption("kind", "QR type", "select", default="text", choices=[{"value": "text", "label": "Link or Text"}, {"value": "wifi", "label": "Wi-Fi Network"}]),
            ToolOption("content", "URL or text", "textarea", placeholder="https://example.com or any text", show_when={"kind": ["text"]}),
            ToolOption("wifi_ssid", "Wi-Fi SSID", "text", placeholder="Network name", show_when={"kind": ["wifi"]}),
            ToolOption("wifi_password", "Wi-Fi password", "password", placeholder="Password", show_when={"kind": ["wifi"]}),
            ToolOption("wifi_security", "Wi-Fi security", "select", default="WPA", choices=[{"value": "WPA", "label": "WPA / WPA2"}, {"value": "WEP", "label": "WEP"}, {"value": "nopass", "label": "Open (no password)"}], show_when={"kind": ["wifi"]}),
            ToolOption("format", "Output format", "select", default="png", choices=[{"value": "png", "label": "PNG"}, {"value": "svg", "label": "SVG (vector)"}]),
            ToolOption("scale", "Scale", "number", default=8, min_val=2, max_val=20),
            ToolOption("dark_color", "QR color", "color", default="#1C2738"),
        ],
        required_python=("segno",),
        handler=handle_qr_maker,
    ),
    ToolSpec(
        id="checksum",
        name="File checksum & verifier",
        group="Utilities",
        description="Compute SHA-256, SHA-1, and MD5 hashes and optionally verify against an expected hash.",
        action_label="Compute checksum",
        accepted_exts=("*",),
        min_files=1,
        max_files=0,
        options=[
            ToolOption("expected_hash", "Expected hash to verify (optional)", "text", placeholder="Paste SHA-256 or MD5 to check")
        ],
        handler=handle_checksum,
    ),
    ToolSpec(
        id="data_convert",
        name="Data & Spreadsheet converter (XLSX / CSV / JSON)",
        group="Convert",
        description="Convert between Excel (.xlsx), CSV, and JSON, or pretty-print/minify JSON files.",
        action_label="Convert data",
        accepted_exts=(".xlsx", ".csv", ".json"),
        options=[
            ToolOption(
                "target_format",
                "Target format",
                "select",
                default="csv",
                choices=[
                    {"value": "csv", "label": "CSV (.csv)"},
                    {"value": "xlsx", "label": "Excel (.xlsx)"},
                    {"value": "json_pretty", "label": "JSON (pretty-printed)"},
                    {"value": "json_min", "label": "JSON (minified)"},
                ],
            )
        ],
        required_python=("openpyxl",),
        handler=handle_data_convert,
    ),
]
