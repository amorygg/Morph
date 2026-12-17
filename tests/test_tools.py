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



