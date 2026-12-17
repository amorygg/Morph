"""Async-friendly background job manager with live SSE progress and real Cancel."""
from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from morph.config import JOBS_DIR, ensure_dirs
from morph.tools.base import CancellationError, JobContext, ToolError, ToolResult, human_size, pack_zip


@dataclass
class JobState:
    id: str
    tool_id: str
    tool_name: str
    status: str = "queued"  # queued, working, done, error, cancelled
    progress: int = 0
    message: str = "Starting..."
    input_size: int = 0
    output_size: int = 0
    output_path: Optional[Path] = None
    output_filename: Optional[str] = None
    output_count: int = 0
    summary: str = ""
    preview_text: Optional[str] = None
    preview_html: Optional[str] = None
    extra_data: Dict[str, Any] = field(default_factory=dict)
    error_message: str = ""
    error_fix: str = ""
    error_code: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    context: Optional[JobContext] = field(default=None, repr=False)

    def to_public_dict(self) -> Dict[str, Any]:
        delta_pct = None
        if self.input_size > 0 and self.output_size > 0:
            delta_pct = round(((self.output_size - self.input_size) / self.input_size) * 100, 1)
        return {
            "id": self.id,
            "tool_id": self.tool_id,
            "tool_name": self.tool_name,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "input_size": self.input_size,
            "input_size_human": human_size(self.input_size) if self.input_size else "0 B",
            "output_size": self.output_size,
            "output_size_human": human_size(self.output_size) if self.output_size else "0 B",
            "delta_pct": delta_pct,
            "output_filename": self.output_filename,
            "output_count": self.output_count,
            "summary": self.summary,
            "preview_text": self.preview_text,
            "preview_html": self.preview_html,
            "extra_data": self.extra_data,
            "error_message": self.error_message,
            "error_fix": self.error_fix,
            "error_code": self.error_code,
            "download_url": f"/api/jobs/{self.id}/download" if self.output_path else None,
            "preview_url": f"/api/jobs/{self.id}/preview" if self.output_path else None,
        }


class JobManager:
    def __init__(self) -> None:
        ensure_dirs()
        self._jobs: Dict[str, JobState] = {}
        self._lock = threading.Lock()

    def get(self, job_id: str) -> Optional[JobState]:
        with self._lock:
            return self._jobs.get(job_id)

    def start_job(
        self,
        tool_id: str,
        tool_name: str,
        input_paths: List[Path],
        options: Dict[str, Any],
        runner: Callable[[List[Path], Dict[str, Any], JobContext], ToolResult],
    ) -> JobState:
        job_id = uuid.uuid4().hex[:12]
        work_dir = JOBS_DIR / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        total_in = sum(p.stat().st_size for p in input_paths if p.exists())

        job = JobState(
            id=job_id,
            tool_id=tool_id,
            tool_name=tool_name,
            status="working",
            progress=2,
            message=f"Running {tool_name}...",
            input_size=total_in,
        )

        def on_progress(pct: int, msg: str) -> None:
            job.progress = pct
            if msg:
                job.message = msg

        ctx = JobContext(
            job_id=job_id,
            work_dir=work_dir,
            on_progress=on_progress,
            cancel_event=job.cancel_event,
        )
        job.context = ctx

        with self._lock:
            self._jobs[job_id] = job

        def _worker() -> None:
            try:
                result = runner(input_paths, options, ctx)
                ctx.check_cancelled()
                outputs = [p for p in result.output_paths if p.exists()]
                if len(outputs) == 1:
                    final_path = outputs[0]
                elif len(outputs) > 1:
                    zip_name = f"{tool_id}_{job_id}.zip"
                    final_path = pack_zip(outputs, work_dir / zip_name)
                else:
                    final_path = None

                job.output_path = final_path
                job.output_filename = final_path.name if final_path else None
                job.output_size = final_path.stat().st_size if final_path else 0
                job.output_count = len(outputs)
                job.summary = result.summary
                job.preview_text = result.preview_text
                job.preview_html = result.preview_html
                job.extra_data = result.extra_data
                job.progress = 100
                job.message = "Completed"
                job.status = "done"
                job.finished_at = time.time()
            except CancellationError:
                job.status = "cancelled"
                job.message = "Cancelled"
                job.finished_at = time.time()
            except ToolError as te:
                job.status = "error"
                job.error_message = te.message
                job.error_fix = te.fix
                job.error_code = te.code
                job.finished_at = time.time()
            except Exception as exc:
                job.status = "error"
                job.error_message = str(exc) or exc.__class__.__name__
                job.error_fix = "Check that the input file is valid and not corrupted."
                job.finished_at = time.time()

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        return job

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if not job:
            return False
        job.cancel_event.set()
        if job.context:
            job.context.cancel_subprocesses()
        if job.status in ("queued", "working"):
            job.status = "cancelled"
            job.message = "Cancelled"
            job.finished_at = time.time()
        return True

    async def stream_events(self, job_id: str):
        """Async generator yielding SSE frames until job finishes."""
        last_payload = ""
        while True:
            job = self.get(job_id)
            if not job:
                yield f"data: {json.dumps({'status': 'error', 'error_message': 'Job not found'})}\n\n"
                return
            payload = json.dumps(job.to_public_dict())
            if payload != last_payload:
                yield f"data: {payload}\n\n"
                last_payload = payload
            if job.status in ("done", "error", "cancelled"):
                return
            await asyncio.sleep(0.18)


job_manager = JobManager()
