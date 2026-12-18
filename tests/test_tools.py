"""End-to-end tests for Morph tools, inspector, recipes, random port picker, and FastAPI endpoints."""
from __future__ import annotations

import io
import time
import zipfile
from pathlib import Path

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from morph.app import app
from morph.inspector import inspect_file
from morph.registry import ALL_TOOLS
from run import pick_random_free_port


def _make_sample_pdf(path: Path, pages: int = 3, text_prefix: str = "Morph Page") -> Path:
    doc = fitz.open()
    for i in range(pages):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), f"{text_prefix} {i + 1}\nSecretWord123\nSample document line.", fontsize=14)
    doc.save(path)
    doc.close()
    return path


def _make_sample_image(path: Path, size=(640, 480), color=(43, 108, 176)) -> Path:
    im = Image.new("RGB", size, color)
    im.save(path, format="PNG")
    return path


def _wait_job(client: TestClient, job_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/jobs/{job_id}")
        assert r.status_code == 200
        data = r.json()
        if data["status"] in ("done", "error", "cancelled"):
            return data
        time.sleep(0.1)
    raise AssertionError(f"Job {job_id} timed out")


def test_random_free_port():
    p1 = pick_random_free_port()
    p2 = pick_random_free_port()
    assert 20000 <= p1 <= 60000
    assert 20000 <= p2 <= 60000


def test_tool_registry_integrity():
    ids = [t.id for t in ALL_TOOLS]
    assert len(ids) == len(set(ids)), "Duplicate tool IDs found"
    assert len(ALL_TOOLS) >= 40


def test_bootstrap_and_homepage():
    with TestClient(app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "Morph" in r_home.text

        r_boot = client.get("/api/bootstrap")
        assert r_boot.status_code == 200
        data = r_boot.json()
        assert len(data["tools"]) >= 40
        assert len(data["recipes"]) >= 4
        assert "capabilities" in data


def test_pdf_workflow_end_to_end(tmp_path: Path):
    pdf1 = _make_sample_pdf(tmp_path / "doc1.pdf", pages=2, text_prefix="Alpha")
    pdf2 = _make_sample_pdf(tmp_path / "doc2.pdf", pages=2, text_prefix="Beta")

    info = inspect_file(pdf1)
    assert info["category"] == "pdf"
    assert info["pages"] == 2

    with TestClient(app) as client:
        # Upload two PDFs
        with pdf1.open("rb") as f1, pdf2.open("rb") as f2:
            up = client.post(
                "/api/upload",
                files=[
                    ("files", ("doc1.pdf", f1, "application/pdf")),
                    ("files", ("doc2.pdf", f2, "application/pdf")),
                ],
            )
        assert up.status_code == 200
        sid = up.json()["session_id"]
        fids = [f["id"] for f in up.json()["files"]]
        assert len(fids) == 2

        # 1. Merge PDF
        r = client.post("/api/run", json={"tool_id": "pdf_merge", "session_id": sid, "file_ids": fids, "options": {}})
        done = _wait_job(client, r.json()["id"])
        assert done["status"] == "done", done
        dl = client.get(done["download_url"])
        assert dl.status_code == 200
        merged_doc = fitz.open(stream=dl.content, filetype="pdf")
        assert merged_doc.page_count == 4
        merged_doc.close()

        # 2. Compress PDF (lossless & medium)
        for mode in ("lossless", "medium"):
            r = client.post(
                "/api/run",
                json={"tool_id": "pdf_compress", "session_id": sid, "file_ids": [fids[0]], "options": {"mode": mode}},
            )
            done = _wait_job(client, r.json()["id"])
            assert done["status"] == "done", done

        # 3. Protect PDF then Unlock PDF + test password_required error
        r = client.post(
            "/api/run",
            json={"tool_id": "pdf_protect", "session_id": sid, "file_ids": [fids[0]], "options": {"user_password": "secret"}},
        )
        done = _wait_job(client, r.json()["id"])
        assert done["status"] == "done", done
        locked_bytes = client.get(done["download_url"]).content

        up_lock = client.post("/api/upload", files=[("files", ("locked.pdf", locked_bytes, "application/pdf"))])
        lock_sid = up_lock.json()["session_id"]
        lock_fid = up_lock.json()["files"][0]["id"]
        assert up_lock.json()["files"][0]["encrypted"] is True

        # Wrong password triggers actionable password_required code
        r_bad = client.post(
            "/api/run",
            json={"tool_id": "pdf_unlock", "session_id": lock_sid, "file_ids": [lock_fid], "options": {"password": "wrong"}},
        )
        bad_res = _wait_job(client, r_bad.json()["id"])
        assert bad_res["status"] == "error"
        assert bad_res["error_code"] == "password_required"

        # Correct password unlocks cleanly
        r_ok = client.post(
            "/api/run",
            json={"tool_id": "pdf_unlock", "session_id": lock_sid, "file_ids": [lock_fid], "options": {"password": "secret"}},
        )
        ok_res = _wait_job(client, r_ok.json()["id"])
        assert ok_res["status"] == "done", ok_res

        # 4. Redact, N-up, Normalize, Grayscale, Page Numbers, Watermark, Compare PDF, Markdown
        for tid, opts, targets in [
            ("pdf_redact", {"terms": "SecretWord123"}, [fids[0]]),
            ("pdf_nup", {"pages_per_sheet": "2"}, [fids[0]]),
            ("pdf_normalize", {"page_size": "A4"}, [fids[0]]),
            ("pdf_grayscale", {"mode": "grayscale"}, [fids[0]]),
            ("pdf_page_numbers", {"position": "bottom-right"}, [fids[0]]),
            ("pdf_watermark", {"text": "DRAFT"}, [fids[0]]),
            ("pdf_to_markdown", {}, [fids[0]]),
            ("pdf_to_images", {"format": "jpg", "dpi": 96}, [fids[0]]),
            ("pdf_to_pptx", {"dpi": 96}, [fids[0]]),
            ("pdf_to_excel", {}, [fids[0]]),
            ("pdf_compare", {}, fids),
        ]:
            r = client.post("/api/run", json={"tool_id": tid, "session_id": sid, "file_ids": targets, "options": opts})
            done = _wait_job(client, r.json()["id"])
            assert done["status"] == "done", f"{tid} failed: {done}"

        # 5. Built-in recipe execution
        r_rec = client.post("/api/recipes/run", json={"recipe_id": "print-ready-slides", "session_id": sid, "file_ids": [fids[0]]})
        done_rec = _wait_job(client, r_rec.json()["id"])
        assert done_rec["status"] == "done", done_rec


def test_images_office_and_utilities(tmp_path: Path):
    img = _make_sample_image(tmp_path / "photo.png")
    with TestClient(app) as client:
        with img.open("rb") as f:
            up = client.post("/api/upload", files=[("files", ("photo.png", f, "image/png"))])
        sid = up.json()["session_id"]
        fid = up.json()["files"][0]["id"]

        for tid, opts in [
            ("image_convert", {"target_format": "webp", "quality": 80}),
            ("image_compress", {"quality": 70, "target_kb": 15}),
            ("image_resize", {"preset": "id_3x4", "mode": "crop"}),
            ("favicon_pack", {}),
            ("remove_metadata", {}),
            ("images_to_pdf", {"page_size": "A4"}),
            ("images_to_pptx", {"aspect": "16:9"}),
            ("pdf_scan", {"auto_crop": True, "enhance": True}),
            ("checksum", {}),
            ("batch_rename", {"prefix": "sample", "padding": 3}),
            ("zip_pack", {"archive_name": "pack.zip"}),
        ]:
            r = client.post("/api/run", json={"tool_id": tid, "session_id": sid, "file_ids": [fid], "options": opts})
            done = _wait_job(client, r.json()["id"])
            assert done["status"] == "done", f"{tid} failed: {done}"

        # QR code (no-file tool)
        r_qr = client.post(
            "/api/run",
            json={"tool_id": "qr_maker", "options": {"kind": "text", "content": "https://example.com", "format": "svg"}},
        )
        done_qr = _wait_job(client, r_qr.json()["id"])
        assert done_qr["status"] == "done", done_qr
        assert done_qr["output_filename"].endswith(".svg")


def test_local_security_headers_and_origin_block():
    with TestClient(app) as client:
        r = client.get("/")
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert "default-src 'self'" in r.headers.get("content-security-policy", "")

        # External site origin must be blocked (CSRF protection for local server)
        blocked = client.get("/api/bootstrap", headers={"Origin": "https://evil.example"})
        assert blocked.status_code == 403

        # Invalid session_id traversal must be rejected
        bad_sid = client.delete("/api/sessions/not-a-valid-id")
        assert bad_sid.status_code == 400


def test_inspector_paper_sizes_and_metadata(tmp_path: Path):
    from morph.inspector import detect_paper_size

    assert detect_paper_size(420, 594) == ("A2", "Portrait")
    assert detect_paper_size(420, 297) == ("A3", "Landscape")
    assert detect_paper_size(210, 297) == ("A4", "Portrait")
    assert detect_paper_size(210, 330) == ("F4 / Folio", "Portrait")

    # Build an A2 + A3 mixed PDF
    mixed_pdf = tmp_path / "mixed.pdf"
    doc = fitz.open()
    doc.new_page(width=420 / 25.4 * 72, height=594 / 25.4 * 72)  # A2 Portrait
    doc.new_page(width=420 / 25.4 * 72, height=297 / 25.4 * 72)  # A3 Landscape
    doc.save(mixed_pdf)
    doc.close()

    info = inspect_file(mixed_pdf)
    props = {p["label"]: p["value"] for p in info["properties"]}
    assert "A2 (Portrait)" in props["Paper sizes"]
    assert "A3 (Landscape)" in props["Paper sizes"]
    assert "Page 1 dimensions" in props
    assert "SHA-256" in props


def test_new_tools_and_output_chaining(tmp_path: Path):
    img1 = _make_sample_image(tmp_path / "id1.png", size=(600, 400), color=(30, 80, 150))
    img2 = _make_sample_image(tmp_path / "id2.png", size=(600, 400), color=(60, 130, 190))
    csv_file = tmp_path / "sales.csv"
    csv_file.write_text("item,qty,price\nPen,10,2.5\nBook,4,15\n", encoding="utf-8")

    with TestClient(app) as client:
        with img1.open("rb") as f1, img2.open("rb") as f2:
            up = client.post(
                "/api/upload",
                files=[
                    ("files", ("id1.png", f1, "image/png")),
                    ("files", ("id2.png", f2, "image/png")),
                ],
            )
        sid = up.json()["session_id"]
        fids = [f["id"] for f in up.json()["files"]]

        # ID / KTP Safe Watermark
        r1 = client.post(
            "/api/run",
            json={"tool_id": "id_safe_watermark", "session_id": sid, "file_ids": [fids[0]], "options": {"purpose": "BANK KYC"}},
        )
        d1 = _wait_job(client, r1.json()["id"])
        assert d1["status"] == "done", d1

        # 1-Click Continue with Output chaining -> compress the watermarked image
        cont = client.post(f"/api/jobs/{d1['id']}/continue")
        assert cont.status_code == 200
        next_sid = cont.json()["session_id"]
        next_fid = cont.json()["files"][0]["id"]
        r_chain = client.post(
            "/api/run",
            json={"tool_id": "image_compress", "session_id": next_sid, "file_ids": [next_fid], "options": {"quality": 70}},
        )
        d_chain = _wait_job(client, r_chain.json()["id"])
        assert d_chain["status"] == "done", d_chain

        # Image Watermark, Image Stitch, Photo Collage
        for tid, targets, opts in [
            ("image_watermark", [fids[0]], {"text": "MORPH", "style": "corner"}),
            ("image_stitch", fids, {"direction": "vertical", "gap": 8}),
            ("image_collage", fids, {"columns": "2", "cell_size": 300}),
        ]:
            rr = client.post("/api/run", json={"tool_id": tid, "session_id": sid, "file_ids": targets, "options": opts})
            dd = _wait_job(client, rr.json()["id"])
            assert dd["status"] == "done", f"{tid} failed: {dd}"

        # Data & Spreadsheet Converter (CSV -> XLSX -> JSON)
        with csv_file.open("rb") as fc:
            up_csv = client.post("/api/upload", files=[("files", ("sales.csv", fc, "text/csv"))])
        csid = up_csv.json()["session_id"]
        cfid = up_csv.json()["files"][0]["id"]

        r_xlsx = client.post("/api/run", json={"tool_id": "data_convert", "session_id": csid, "file_ids": [cfid], "options": {"target_format": "xlsx"}})
        d_xlsx = _wait_job(client, r_xlsx.json()["id"])
        assert d_xlsx["status"] == "done", d_xlsx

        # Chain XLSX output directly to pretty JSON
        cont_x = client.post(f"/api/jobs/{d_xlsx['id']}/continue")
        assert cont_x.status_code == 200
        r_json = client.post(
            "/api/run",
            json={
                "tool_id": "data_convert",
                "session_id": cont_x.json()["session_id"],
                "file_ids": [cont_x.json()["files"][0]["id"]],
                "options": {"target_format": "json_pretty"},
            },
        )
        d_json = _wait_job(client, r_json.json()["id"])
        assert d_json["status"] == "done", d_json
        assert "Pen" in (d_json.get("preview_text") or "")


def test_regression_all_17_reported_bugs(tmp_path: Path):
    import csv
    import json
    import openpyxl
    import pikepdf
    import pillow_heif
    import threading
    from morph.tools.base import JobContext, ToolError, parse_page_selection
    from morph.tools.pdf_compress import _compress_with_pymupdf

    ctx_dir = tmp_path / "work"
    ctx_dir.mkdir()
    ctx = JobContext("reg", ctx_dir, lambda p, m: None, threading.Event())

    # --- Bug 1: Compress PDF without Ghostscript must store uncompressed DCTDecode JPEG stream ---
    big_img = tmp_path / "big.png"
    # Noisy gradient image > 12 KB so compressor re-encodes it
    grad = Image.new("RGB", (500, 500))
    grad.putdata([((x * 3) % 255, (y * 5) % 255, ((x + y) * 7) % 255) for y in range(500) for x in range(500)])
    grad.save(big_img, format="PNG")
    pdf_img = tmp_path / "with_img.pdf"
    doc = fitz.open()
    p = doc.new_page(width=595, height=842)
    p.insert_image(fitz.Rect(40, 40, 540, 540), filename=str(big_img))
    doc.save(pdf_img)
    doc.close()

    comp_out = tmp_path / "comp_pymupdf.pdf"
    _compress_with_pymupdf(pdf_img, comp_out, jpeg_quality=60, max_dim=400, ctx=ctx)
    cdoc = fitz.open(comp_out)
    xrefs = [im[0] for im in cdoc[0].get_images(full=True)]
    assert xrefs
    extracted = cdoc.extract_image(xrefs[0])
    # Must open cleanly as valid JPEG bytes (not double-flate corrupted)
    assert extracted["image"][:2] == b"\xff\xd8"
    opened = Image.open(io.BytesIO(extracted["image"]))
    opened.verify()
    cdoc.close()

    # --- Bug 2: Remove metadata must preserve palette ("P") PNG colors (not turn black) ---
    pal_png = tmp_path / "palette.png"
    Image.new("RGB", (60, 60), (43, 108, 176)).convert("P", palette=Image.Palette.ADAPTIVE).save(pal_png, format="PNG")
    with TestClient(app) as client:
        with pal_png.open("rb") as fp:
            up_p = client.post("/api/upload", files=[("files", ("palette.png", fp, "image/png"))])
        r_rm = client.post(
            "/api/run",
            json={"tool_id": "remove_metadata", "session_id": up_p.json()["session_id"], "file_ids": [up_p.json()["files"][0]["id"]], "options": {}},
        )
        d_rm = _wait_job(client, r_rm.json()["id"])
        assert d_rm["status"] == "done", d_rm
        cleaned_im = Image.open(io.BytesIO(client.get(d_rm["download_url"]).content)).convert("RGB")
        px = cleaned_im.getpixel((30, 30))
        assert px != (0, 0, 0) and px[2] > 140, f"Palette PNG turned wrong color: {px}"

        # --- Bug 3: Cross-origin bypass http://localhost.evil.com must be blocked ---
        bypass = client.get("/api/bootstrap", headers={"Origin": "http://localhost.evil.com"})
        assert bypass.status_code == 403
        bypass2 = client.get("/api/bootstrap", headers={"Origin": "http://127.0.0.1.attacker.io"})
        assert bypass2.status_code == 403
        ok_orig = client.get("/api/bootstrap", headers={"Origin": "http://localhost:3000"})
        assert ok_orig.status_code == 200

        # --- Bug 4: Shareable Photo & Clean Scan recipes must succeed on HEIC ---
        heic_path = tmp_path / "phone.heic"
        heif_file = pillow_heif.from_pillow(Image.new("RGB", (320, 240), (80, 140, 200)))
        heif_file.save(heic_path)
        with heic_path.open("rb") as fh:
            up_h = client.post("/api/upload", files=[("files", ("phone.heic", fh, "image/heic"))])
        h_sid = up_h.json()["session_id"]
        h_fid = up_h.json()["files"][0]["id"]
        for rec_id in ("shareable-photo", "clean-scan-pdf"):
            r_rec = client.post("/api/recipes/run", json={"recipe_id": rec_id, "session_id": h_sid, "file_ids": [h_fid]})
            d_rec = _wait_job(client, r_rec.json()["id"])
            assert d_rec["status"] == "done", f"Recipe {rec_id} failed on HEIC: {d_rec}"

        # --- Bug 5 & 16: Entering 0 must NOT fall back to defaults ---
        pdf3 = _make_sample_pdf(tmp_path / "three.pdf", pages=3)
        with pdf3.open("rb") as f3:
            up3 = client.post("/api/upload", files=[("files", ("three.pdf", f3, "application/pdf"))])
        sid3, fid3 = up3.json()["session_id"], up3.json()["files"][0]["id"]

        # Page numbers start_num=0 -> "0" appears on page 1
        r_pn = client.post("/api/run", json={"tool_id": "pdf_page_numbers", "session_id": sid3, "file_ids": [fid3], "options": {"start_num": 0, "format": "PG:{n}"}})
        d_pn = _wait_job(client, r_pn.json()["id"])
        assert d_pn["status"] == "done", d_pn
        pn_doc = fitz.open(stream=client.get(d_pn["download_url"]).content, filetype="pdf")
        assert "PG:0" in pn_doc[0].get_text("text")
        pn_doc.close()

        # N-up margin=0 & Watermark angle=0
        r_nu = client.post("/api/run", json={"tool_id": "pdf_nup", "session_id": sid3, "file_ids": [fid3], "options": {"pages_per_sheet": "2", "margin_pt": 0}})
        assert _wait_job(client, r_nu.json()["id"])["status"] == "done"
        r_wm = client.post("/api/run", json={"tool_id": "pdf_watermark", "session_id": sid3, "file_ids": [fid3], "options": {"text": "ZERO", "angle": 0}})
        assert _wait_job(client, r_wm.json()["id"])["status"] == "done"

        # Batch rename start_num=0 -> first file ends with -00.png
        r_br = client.post("/api/run", json={"tool_id": "batch_rename", "session_id": up_p.json()["session_id"], "file_ids": [up_p.json()["files"][0]["id"]], "options": {"prefix": "item", "start_num": 0, "padding": 2}})
        d_br = _wait_job(client, r_br.json()["id"])
        assert d_br["status"] == "done" and d_br["output_filename"] == "item-00.png", d_br

        # --- Bug 6: Organize PDF with single page number "3" and JSON list [3, 1] ---
        r_org = client.post("/api/run", json={"tool_id": "pdf_organize", "session_id": sid3, "file_ids": [fid3], "options": {"page_plan": "3"}})
        d_org = _wait_job(client, r_org.json()["id"])
        assert d_org["status"] == "done", d_org
        org_doc = fitz.open(stream=client.get(d_org["download_url"]).content, filetype="pdf")
        assert org_doc.page_count == 1 and "Morph Page 3" in org_doc[0].get_text("text")
        org_doc.close()

        r_org2 = client.post("/api/run", json={"tool_id": "pdf_organize", "session_id": sid3, "file_ids": [fid3], "options": {"page_plan": "[3, 1]"}})
        d_org2 = _wait_job(client, r_org2.json()["id"])
        assert d_org2["status"] == "done", d_org2
        org_doc2 = fitz.open(stream=client.get(d_org2["download_url"]).content, filetype="pdf")
        assert org_doc2.page_count == 2 and "Morph Page 3" in org_doc2[0].get_text("text") and "Morph Page 1" in org_doc2[1].get_text("text")
        org_doc2.close()

        # --- Bug 7: Crop PDF on rotated pages (90, 180, 270) ---
        rot_pdf = tmp_path / "rotated.pdf"
        rdoc = fitz.open()
        for deg in (0, 90, 180, 270):
            rp = rdoc.new_page(width=595, height=842)
            rp.set_rotation(deg)
        rdoc.save(rot_pdf)
        rdoc.close()
        with rot_pdf.open("rb") as fr:
            up_r = client.post("/api/upload", files=[("files", ("rotated.pdf", fr, "application/pdf"))])
        r_cr = client.post("/api/run", json={"tool_id": "pdf_crop", "session_id": up_r.json()["session_id"], "file_ids": [up_r.json()["files"][0]["id"]], "options": {"unit": "mm", "top": 10, "right": 10, "bottom": 10, "left": 10}})
        d_cr = _wait_job(client, r_cr.json()["id"])
        assert d_cr["status"] == "done", d_cr

        # --- Bug 8: CMYK JPEG to PNG ---
        cmyk_jpg = tmp_path / "cmyk.jpg"
        Image.new("CMYK", (120, 80), (10, 80, 90, 0)).save(cmyk_jpg, format="JPEG")
        with cmyk_jpg.open("rb") as fc:
            up_c = client.post("/api/upload", files=[("files", ("cmyk.jpg", fc, "image/jpeg"))])
        r_c = client.post("/api/run", json={"tool_id": "image_convert", "session_id": up_c.json()["session_id"], "file_ids": [up_c.json()["files"][0]["id"]], "options": {"target_format": "png"}})
        d_c = _wait_job(client, r_c.json()["id"])
        assert d_c["status"] == "done", d_c

        # --- Bug 9: Letters in page-range field produce friendly ToolError ---
        with pytest.raises(ToolError) as exc_info:
            parse_page_selection("abc", 5)
        assert "Invalid page selection" in exc_info.value.message

        # --- Bug 10 & 16: Transparent PNG in Stitch & Collage (white bg, NOT black) + Collage gap=0 ---
        tr_png = tmp_path / "transparent.png"
        t_im = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        t_im.putpixel((50, 50), (200, 0, 0, 255))
        t_im.save(tr_png, format="PNG")
        with tr_png.open("rb") as ft1, tr_png.open("rb") as ft2:
            up_tr = client.post("/api/upload", files=[("files", ("t1.png", ft1, "image/png")), ("files", ("t2.png", ft2, "image/png"))])
        tr_sid = up_tr.json()["session_id"]
        tr_fids = [x["id"] for x in up_tr.json()["files"]]

        r_st = client.post("/api/run", json={"tool_id": "image_stitch", "session_id": tr_sid, "file_ids": tr_fids, "options": {"direction": "vertical", "format": "png", "bg_color": "#FFFFFF"}})
        d_st = _wait_job(client, r_st.json()["id"])
        assert d_st["status"] == "done", d_st
        st_im = Image.open(io.BytesIO(client.get(d_st["download_url"]).content))
        assert st_im.getpixel((5, 5)) == (255, 255, 255)

        r_col = client.post("/api/run", json={"tool_id": "image_collage", "session_id": tr_sid, "file_ids": tr_fids, "options": {"columns": "2", "cell_size": 200, "gap": 0, "bg_color": "#FFFFFF"}})
        d_col = _wait_job(client, r_col.json()["id"])
        assert d_col["status"] == "done", d_col
        col_im = Image.open(io.BytesIO(client.get(d_col["download_url"]).content))
        assert col_im.size == (400, 200), f"Expected 400x200 with gap=0, got {col_im.size}"
        assert col_im.getpixel((5, 5))[0] > 240

        # --- Bug 11: Stitch > 65,500 px saved as JPG auto-scales cleanly without crashing ---
        tall_img = tmp_path / "tall.png"
        Image.new("RGB", (60, 20000), (100, 150, 200)).save(tall_img, format="PNG")
        with tall_img.open("rb") as a1, tall_img.open("rb") as a2, tall_img.open("rb") as a3, tall_img.open("rb") as a4:
            up_tall = client.post(
                "/api/upload",
                files=[
                    ("files", ("t1.png", a1, "image/png")),
                    ("files", ("t2.png", a2, "image/png")),
                    ("files", ("t3.png", a3, "image/png")),
                    ("files", ("t4.png", a4, "image/png")),
                ],
            )
        r_huge = client.post(
            "/api/run",
            json={"tool_id": "image_stitch", "session_id": up_tall.json()["session_id"], "file_ids": [x["id"] for x in up_tall.json()["files"]], "options": {"direction": "vertical", "format": "jpg"}},
        )
        d_huge = _wait_job(client, r_huge.json()["id"])
        assert d_huge["status"] == "done", d_huge
        huge_im = Image.open(io.BytesIO(client.get(d_huge["download_url"]).content))
        assert huge_im.height <= 65000

        # --- Bug 12: Nested JSON -> XLSX & valid JSON in CSV ---
        nested_json = tmp_path / "nested.json"
        nested_json.write_text(json.dumps([{"id": 1, "meta": {"name": "A"}, "tags": ["x", "y"]}]), encoding="utf-8")
        with nested_json.open("rb") as fj:
            up_j = client.post("/api/upload", files=[("files", ("nested.json", fj, "application/json"))])
        jsid, jfid = up_j.json()["session_id"], up_j.json()["files"][0]["id"]

        r_jx = client.post("/api/run", json={"tool_id": "data_convert", "session_id": jsid, "file_ids": [jfid], "options": {"target_format": "xlsx"}})
        d_jx = _wait_job(client, r_jx.json()["id"])
        assert d_jx["status"] == "done", d_jx

        r_jc = client.post("/api/run", json={"tool_id": "data_convert", "session_id": jsid, "file_ids": [jfid], "options": {"target_format": "csv"}})
        d_jc = _wait_job(client, r_jc.json()["id"])
        assert d_jc["status"] == "done", d_jc
        csv_text = client.get(d_jc["download_url"]).text
        assert '{"name": "A"}' in csv_text or '"{""name"": ""A""}"' in csv_text

        # --- Bugs 13, 14, 15: Semicolon CSV, multiline quoted field, clean text-forced formula safety, and numeric cells ---
        tricky_csv = tmp_path / "indo.csv"
        tricky_csv.write_text(
            'nama;catatan;rumus;telepon;dash;qty;delta;nik\n'
            'Budi;"baris1\nbaris2";=1+1;+62 812-3456-7890;-;42;-5;081234567890\n',
            encoding="utf-8",
        )
        with tricky_csv.open("rb") as fcsv:
            up_csv = client.post("/api/upload", files=[("files", ("indo.csv", fcsv, "text/csv"))])
        csid, cfid = up_csv.json()["session_id"], up_csv.json()["files"][0]["id"]

        r_cx = client.post("/api/run", json={"tool_id": "data_convert", "session_id": csid, "file_ids": [cfid], "options": {"target_format": "xlsx"}})
        d_cx = _wait_job(client, r_cx.json()["id"])
        assert d_cx["status"] == "done", d_cx
        wb = openpyxl.load_workbook(io.BytesIO(client.get(d_cx["download_url"]).content), data_only=False)
        ws = wb.active
        assert ws["A1"].value == "nama" and ws["B1"].value == "catatan" and ws["C1"].value == "rumus"
        assert ws["B2"].value == "baris1\nbaris2"
        # Formula text stays exact "=1+1" (no visible leading quote) with data_type == "s"
        assert ws["C2"].data_type == "s" and ws["C2"].value == "=1+1"
        assert ws["D2"].data_type == "s" and ws["D2"].value == "+62 812-3456-7890"
        assert ws["E2"].data_type == "s" and ws["E2"].value == "-"
        # True numbers become numeric cells ('n') so Excel formulas like SUM() work
        assert ws["F2"].data_type == "n" and ws["F2"].value == 42
        assert ws["G2"].data_type == "n" and ws["G2"].value == -5
        # Leading-zero phone/ID stays text ('s') so leading zero isn't stripped
        assert ws["H2"].data_type == "s" and ws["H2"].value == "081234567890"

        # --- Bug 17: Password-protected PDF in ID Safe Watermark & Stitch ---
        enc_pdf = tmp_path / "enc.pdf"
        with pikepdf.open(pdf3) as pp:
            pp.save(enc_pdf, encryption=pikepdf.Encryption(user="pass123", owner="pass123", R=6))
        with enc_pdf.open("rb") as fe:
            up_e = client.post("/api/upload", files=[("files", ("enc.pdf", fe, "application/pdf"))])
        esid, efid = up_e.json()["session_id"], up_e.json()["files"][0]["id"]

        for tid in ("id_safe_watermark", "image_stitch"):
            r_no_pw = client.post("/api/run", json={"tool_id": tid, "session_id": esid, "file_ids": [efid], "options": {}})
            d_no_pw = _wait_job(client, r_no_pw.json()["id"])
            assert d_no_pw["status"] == "error" and d_no_pw["error_code"] == "password_required", f"{tid}: {d_no_pw}"

            r_with_pw = client.post("/api/run", json={"tool_id": tid, "session_id": esid, "file_ids": [efid], "options": {"password": "pass123"}})
            d_with_pw = _wait_job(client, r_with_pw.json()["id"])
            assert d_with_pw["status"] == "done", f"{tid} with password failed: {d_with_pw}"


def test_mp4_to_mp3_and_selective_packs():
    import subprocess
    import sys
    from morph.registry import get_tool

    # Dedicated MP4 to MP3 tool exists with bitrate + trim options
    tool = get_tool("mp4_to_mp3")
    assert tool is not None
    assert tool.name == "MP4 to MP3"
    assert ".mp4" in tool.accepted_exts
    opt_names = {o.name for o in tool.options}
    assert {"bitrate", "start", "end"}.issubset(opt_names)

    # Selective packs API returns catalog and rejects unknown pack IDs
    with TestClient(app) as client:
        r = client.get("/api/packs")
        assert r.status_code == 200
        packs = r.json()["packs"]
        pack_ids = {p["id"] for p in packs}
        assert {"core", "pdf", "images", "office", "ffmpeg"}.issubset(pack_ids)

        bad = client.post("/api/packs/install", json={"pack_ids": ["nonexistent_pack"]})
        assert bad.status_code == 400

    # setup.py --list works cleanly with zero side effects
    proc = subprocess.run([sys.executable, "setup.py", "--list"], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0
    assert "ffmpeg" in proc.stdout and "MP4 to MP3" in proc.stdout





