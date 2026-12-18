"""Morph FastAPI application — private local file, PDF, image, office, and media utility."""
from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from morph.capabilities import get_capabilities, has_python_module
from morph.config import BASE_DIR, MAX_SESSION_AGE_SECONDS, UPLOADS_DIR, cleanup_temp_files, ensure_dirs, sanitize_filename
from morph.inspector import inspect_file
from morph.jobs import job_manager
from morph.packs import PACKS_BY_ID, install_packs, list_packs_status
from morph.recipes import delete_custom_recipe, load_recipes, run_recipe, save_custom_recipe
from morph.registry import get_tool, list_tools
from morph.tools.base import ToolError, ToolResult
from morph.watch_folder import watch_service

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"
SAFE_ID_RE = re.compile(r"^[a-f0-9]{8,24}$")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_dirs()
    cleanup_temp_files(max_age_seconds=MAX_SESSION_AGE_SECONDS)
    yield
    watch_service.stop()


app = FastAPI(title="Morph", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def local_security_middleware(request: Request, call_next):
    """Block cross-origin browser requests from external sites and add strict local security headers."""
    origin = request.headers.get("origin")
    if origin:
        parsed = urlparse(origin)
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"detail": "Cross-origin requests from external sites are blocked."}, status_code=403)

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; frame-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'"
    )
    return response


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# Track uploaded sessions: session_id -> list of file metadata dicts with local paths
SESSIONS: Dict[str, List[Dict[str, Any]]] = {}


def _validate_session_id(session_id: str) -> str:
    if not SAFE_ID_RE.match(session_id or ""):
        raise HTTPException(status_code=400, detail="Invalid session identifier")
    return session_id


def _resolve_session_files(session_id: str, file_ids: Optional[List[str]] = None) -> List[Path]:
    items = SESSIONS.get(session_id, [])
    if file_ids:
        by_id = {it["id"]: Path(it["path"]) for it in items}
        return [by_id[fid] for fid in file_ids if fid in by_id and by_id[fid].exists()]
    return [Path(it["path"]) for it in items if Path(it["path"]).exists()]


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


@app.get("/api/health")
async def api_health():
    return {"status": "ok", "app": "Morph"}


@app.get("/api/bootstrap")
async def api_bootstrap():
    """Return tools, recipes, packs, watch folder status, and system capability report."""
    return {
        "tools": list_tools(),
        "recipes": load_recipes(),
        "packs": list_packs_status(),
        "watch": watch_service.status(),
        "capabilities": get_capabilities(),
    }


@app.get("/api/packs")
async def api_packs():
    return {"packs": list_packs_status()}


class InstallPacksPayload(BaseModel):
    pack_ids: List[str]


@app.post("/api/packs/install")
async def api_install_packs(payload: InstallPacksPayload):
    valid = [pid for pid in payload.pack_ids if pid in PACKS_BY_ID]
    if not valid:
        raise HTTPException(status_code=400, detail="Select at least one valid feature pack to install.")

    def _run_install(_files, _opts, ctx):
        succeeded, errors = install_packs(valid, ctx=ctx)
        if errors and not succeeded:
            raise ToolError("Pack installation failed.", " | ".join(errors))
        msg = f"Installed pack(s): {', '.join(succeeded)}." if succeeded else "Finished install check."
        if errors:
            msg += f" Notes: {' | '.join(errors)}"
        return ToolResult(output_paths=[], summary=msg, extra_data={"installed": succeeded, "errors": errors})

    job = job_manager.start_job(
        tool_id="pack_installer",
        tool_name=f"Install {len(valid)} pack(s)",
        input_paths=[],
        options={},
        runner=_run_install,
    )
    return job.to_public_dict()


@app.post("/api/upload")
async def api_upload(
    files: List[UploadFile] = File(...),
    session_id: Optional[str] = Form(None),
):
    """Upload one or more files (or pasted clipboard images) into a local temp session and inspect immediately."""
    ensure_dirs()
    sid = session_id if session_id and session_id in SESSIONS else uuid.uuid4().hex[:12]
    session_dir = UPLOADS_DIR / sid
    session_dir.mkdir(parents=True, exist_ok=True)
    SESSIONS.setdefault(sid, [])

    added = []
    for uf in files:
        fid = uuid.uuid4().hex[:10]
        safe_name = sanitize_filename(uf.filename or f"pasted_{fid}.png")
        dest = session_dir / f"{fid}_{safe_name}"
        def _save_and_inspect(src_file, target_path: Path, clean_path: Path):
            with target_path.open("wb") as out:
                shutil.copyfileobj(src_file, out)
            final = target_path
            if not clean_path.exists():
                target_path.rename(clean_path)
                final = clean_path
            return final, inspect_file(final)

        dest, info = await asyncio.to_thread(_save_and_inspect, uf.file, dest, session_dir / safe_name)
        record = {
            "id": fid,
            "path": str(dest),
            **info,
        }
        SESSIONS[sid].append(record)
        added.append({k: v for k, v in record.items() if k != "path"})

    public_files = [{k: v for k, v in rec.items() if k != "path"} for rec in SESSIONS[sid]]
    return {"session_id": sid, "added": added, "files": public_files}


@app.delete("/api/sessions/{session_id}")
async def api_clear_session(session_id: str):
    sid = _validate_session_id(session_id)
    SESSIONS.pop(sid, None)
    session_dir = UPLOADS_DIR / sid
    if session_dir.exists():
        shutil.rmtree(session_dir, ignore_errors=True)
    return {"cleared": True}


@app.delete("/api/sessions/{session_id}/files/{file_id}")
async def api_remove_session_file(session_id: str, file_id: str):
    items = SESSIONS.get(session_id, [])
    remaining = []
    for rec in items:
        if rec["id"] == file_id:
            try:
                Path(rec["path"]).unlink(missing_ok=True)
            except OSError:
                pass
        else:
            remaining.append(rec)
    SESSIONS[session_id] = remaining
    return {"files": [{k: v for k, v in r.items() if k != "path"} for r in remaining]}


@app.post("/api/sessions/{session_id}/reorder")
async def api_reorder_session(session_id: str, payload: Dict[str, Any]):
    order = payload.get("file_ids", [])
    items = SESSIONS.get(session_id, [])
    by_id = {r["id"]: r for r in items}
    reordered = [by_id[fid] for fid in order if fid in by_id]
    for r in items:
        if r["id"] not in set(order):
            reordered.append(r)
    SESSIONS[session_id] = reordered
    return {"files": [{k: v for k, v in r.items() if k != "path"} for r in reordered]}


@app.get("/api/sessions/{session_id}/files/{file_id}/pdf-page/{page_num}")
async def api_pdf_page_preview(session_id: str, file_id: str, page_num: int, dpi: int = 96, password: str = ""):
    """Render a single PDF page to PNG for visual Organize, Edit, and Sign tools."""
    paths = _resolve_session_files(session_id, [file_id])
    if not paths:
        raise HTTPException(status_code=404, detail="File not found")
    if not has_python_module("fitz"):
        raise HTTPException(status_code=503, detail="PyMuPDF is not installed")
    import pymupdf as fitz

    doc = fitz.open(paths[0])
    try:
        if doc.is_encrypted and not doc.authenticate(password):
            raise HTTPException(status_code=401, detail="PDF is password-protected")
        idx = max(0, min(page_num - 1, doc.page_count - 1))
        pix = doc[idx].get_pixmap(dpi=min(max(dpi, 48), 180))
        return Response(content=pix.tobytes("png"), media_type="image/png")
    finally:
        doc.close()


@app.get("/api/sessions/{session_id}/files/{file_id}/pdf-forms")
async def api_pdf_forms_inspect(session_id: str, file_id: str, password: str = ""):
    """List interactive AcroForm fields in a PDF so the UI can render inputs cleanly."""
    paths = _resolve_session_files(session_id, [file_id])
    if not paths:
        raise HTTPException(status_code=404, detail="File not found")
    import pymupdf as fitz

    doc = fitz.open(paths[0])
    fields = []
    seen = set()
    try:
        if doc.is_encrypted and not doc.authenticate(password):
            raise HTTPException(status_code=401, detail="PDF is password-protected")
        for pno, page in enumerate(doc, 1):
            for w in page.widgets() or []:
                if not w.field_name or w.field_name in seen:
                    continue
                seen.add(w.field_name)
                ftype = "checkbox" if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX else "text"
                fields.append(
                    {
                        "name": w.field_name,
                        "label": w.field_label or w.field_name,
                        "type": ftype,
                        "value": w.field_value or "",
                        "page": pno,
                    }
                )
    finally:
        doc.close()
    return {"fields": fields}


class RunToolPayload(BaseModel):
    tool_id: str
    session_id: Optional[str] = None
    file_ids: Optional[List[str]] = None
    options: Dict[str, Any] = {}


@app.post("/api/run")
async def api_run_tool(payload: RunToolPayload):
    tool = get_tool(payload.tool_id)
    if not tool or not tool.handler:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {payload.tool_id}")

    paths = _resolve_session_files(payload.session_id, payload.file_ids) if payload.session_id else []
    if len(paths) < tool.min_files:
        raise HTTPException(
            status_code=400,
            detail=f"{tool.name} requires at least {tool.min_files} file(s).",
        )

    job = job_manager.start_job(
        tool_id=tool.id,
        tool_name=tool.name,
        input_paths=paths,
        options=payload.options,
        runner=tool.handler,
    )
    return job.to_public_dict()


class RunRecipePayload(BaseModel):
    recipe_id: str
    session_id: str
    file_ids: Optional[List[str]] = None


@app.post("/api/recipes/run")
async def api_run_recipe(payload: RunRecipePayload):
    paths = _resolve_session_files(payload.session_id, payload.file_ids)
    if not paths:
        raise HTTPException(status_code=400, detail="Drop at least one file before running a recipe.")
    recipes = {r["id"]: r for r in load_recipes()}
    rec = recipes.get(payload.recipe_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Recipe not found")

    job = job_manager.start_job(
        tool_id=f"recipe:{rec['id']}",
        tool_name=rec["name"],
        input_paths=paths,
        options={},
        runner=lambda f, _o, ctx: run_recipe(rec["id"], f, ctx, get_tool),
    )
    return job.to_public_dict()


@app.post("/api/recipes")
async def api_save_recipe(payload: Dict[str, Any]):
    try:
        saved = save_custom_recipe(payload)
        return {"recipe": saved, "recipes": load_recipes()}
    except ToolError as te:
        raise HTTPException(status_code=400, detail=te.message)


@app.delete("/api/recipes/{recipe_id}")
async def api_delete_recipe(recipe_id: str):
    deleted = delete_custom_recipe(recipe_id)
    return {"deleted": deleted, "recipes": load_recipes()}


@app.get("/api/jobs/{job_id}")
async def api_job_status(job_id: str):
    job = job_manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job.to_public_dict()


@app.get("/api/jobs/{job_id}/events")
async def api_job_events(job_id: str):
    return StreamingResponse(job_manager.stream_events(job_id), media_type="text/event-stream")


@app.post("/api/jobs/{job_id}/cancel")
async def api_job_cancel(job_id: str):
    ok = job_manager.cancel(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"cancelled": True}


@app.get("/api/jobs/{job_id}/download")
async def api_job_download(job_id: str):
    job = job_manager.get(job_id)
    if not job or not job.output_path or not job.output_path.exists():
        raise HTTPException(status_code=404, detail="Output file not available")
    return FileResponse(
        path=str(job.output_path),
        filename=job.output_filename or job.output_path.name,
        media_type="application/octet-stream",
    )


@app.get("/api/jobs/{job_id}/preview")
async def api_job_preview(job_id: str):
    """Inline preview for images, PDFs, SVG, audio, video, or text outputs."""
    job = job_manager.get(job_id)
    if not job or not job.output_path or not job.output_path.exists():
        raise HTTPException(status_code=404, detail="Output file not available")
    mime, _ = mimetypes.guess_type(str(job.output_path))
    return FileResponse(
        path=str(job.output_path),
        media_type=mime or "application/octet-stream",
    )


@app.post("/api/jobs/{job_id}/continue")
async def api_job_continue(job_id: str):
    """Load a completed job's output file directly into a new active workspace session for chaining."""
    job = job_manager.get(job_id)
    if not job or not job.output_path or not job.output_path.exists():
        raise HTTPException(status_code=404, detail="Output file not available")

    ensure_dirs()
    sid = uuid.uuid4().hex[:12]
    session_dir = UPLOADS_DIR / sid
    session_dir.mkdir(parents=True, exist_ok=True)

    fid = uuid.uuid4().hex[:10]
    safe_name = sanitize_filename(job.output_filename or job.output_path.name)
    dest = session_dir / safe_name

    def _copy_and_inspect():
        shutil.copy2(job.output_path, dest)
        return inspect_file(dest)

    info = await asyncio.to_thread(_copy_and_inspect)
    record = {"id": fid, "path": str(dest), **info}
    SESSIONS[sid] = [record]
    public_files = [{k: v for k, v in record.items() if k != "path"}]
    return {"session_id": sid, "files": public_files}


@app.get("/api/watch")
async def api_watch_status():
    return watch_service.status()


@app.post("/api/watch/start")
async def api_watch_start(payload: Dict[str, Any]):
    try:
        return watch_service.configure_and_start(
            folder=str(payload.get("folder", "")),
            mode=str(payload.get("mode", "tool")),
            target_id=str(payload.get("target_id", "")),
            options=payload.get("options") or {},
            get_tool_fn=get_tool,
            run_recipe_fn=run_recipe,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@app.post("/api/watch/stop")
async def api_watch_stop():
    return watch_service.stop()


@app.post("/api/cleanup")
async def api_cleanup_temp():
    SESSIONS.clear()
    removed = cleanup_temp_files(max_age_seconds=0)
    return {"removed": removed}


@app.post("/api/shutdown")
async def api_shutdown():
    """Cleanly stop the local Morph server (used when launched silently via Windows shortcut)."""
    from morph.config import APP_DATA_DIR

    SESSIONS.clear()
    watch_service.stop()
    cleanup_temp_files(max_age_seconds=0)
    (APP_DATA_DIR / "active_instance.json").unlink(missing_ok=True)

    def _exit_soon() -> None:
        time.sleep(0.25)
        os._exit(0)

    threading.Thread(target=_exit_soon, daemon=True).start()
    return {"shutting_down": True}
