"""Background watch folder service: auto-runs a tool or recipe on new files."""
from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from morph.capabilities import has_python_module
from morph.config import WATCH_CONFIG_FILE, ensure_dirs
from morph.tools.base import JobContext


class WatchFolderService:
    def __init__(self) -> None:
        ensure_dirs()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._active = False
        self._config: Dict[str, Any] = self._load_config()
        self._log: List[Dict[str, str]] = []
        self._seen: Dict[str, float] = {}

    def _load_config(self) -> Dict[str, Any]:
        if WATCH_CONFIG_FILE.exists():
            try:
                return json.loads(WATCH_CONFIG_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "folder": "",
            "mode": "tool",  # "tool" or "recipe"
            "target_id": "pdf_compress",
            "options": {},
            "enabled": False,
        }

    def _save_config(self) -> None:
        WATCH_CONFIG_FILE.write_text(json.dumps(self._config, indent=2), encoding="utf-8")

    def status(self) -> Dict[str, Any]:
        return {
            "active": self._active,
            "config": self._config,
            "recent_log": self._log[-20:],
        }

    def configure_and_start(
        self,
        folder: str,
        mode: str,
        target_id: str,
        options: Dict[str, Any],
        get_tool_fn,
        run_recipe_fn,
    ) -> Dict[str, Any]:
        self.stop()
        folder_path = Path(folder).expanduser().resolve()
        if not folder_path.exists() or not folder_path.is_dir():
            raise ValueError(f"Watch folder does not exist: {folder_path}")

        self._config = {
            "folder": str(folder_path),
            "mode": mode,
            "target_id": target_id,
            "options": options or {},
            "enabled": True,
        }
        self._save_config()
        self._stop_event.clear()
        self._seen = {str(p): p.stat().st_mtime for p in folder_path.iterdir() if p.is_file()}
        self._active = True

        def _poll_loop() -> None:
            out_dir = folder_path / "morph_output"
            out_dir.mkdir(exist_ok=True)
            while not self._stop_event.is_set():
                try:
                    for item in folder_path.iterdir():
                        if not item.is_file() or item.name.startswith("."):
                            continue
                        key = str(item)
                        mtime = item.stat().st_mtime
                        if key in self._seen and self._seen[key] >= mtime:
                            continue
                        # Wait briefly so file finishes writing
                        time.sleep(0.5)
                        self._seen[key] = item.stat().st_mtime
                        self._process_one(item, out_dir, get_tool_fn, run_recipe_fn)
                except Exception as exc:
                    self._append_log(f"Watch error: {exc}", "error")
                self._stop_event.wait(1.5)
            self._active = False

        self._thread = threading.Thread(target=_poll_loop, daemon=True)
        self._thread.start()
        self._append_log(f"Watching {folder_path}", "info")
        return self.status()

    def _process_one(self, item: Path, out_dir: Path, get_tool_fn, run_recipe_fn) -> None:
        work_dir = out_dir / f".tmp_{item.stem}_{int(time.time())}"
        work_dir.mkdir(parents=True, exist_ok=True)
        ctx = JobContext(
            job_id="watch",
            work_dir=work_dir,
            on_progress=lambda p, m: None,
            cancel_event=self._stop_event,
        )
        try:
            mode = self._config.get("mode", "tool")
            target_id = self._config.get("target_id", "")
            if mode == "recipe":
                res = run_recipe_fn(target_id, [item], ctx, get_tool_fn)
            else:
                tool = get_tool_fn(target_id)
                if not tool or not tool.handler:
                    return
                ext = item.suffix.lower()
                if "*" not in tool.accepted_exts and ext not in tool.accepted_exts:
                    return
                res = tool.handler([item], self._config.get("options", {}), ctx)
            for out_file in res.output_paths:
                dest = out_dir / out_file.name
                shutil.copy2(out_file, dest)
            self._append_log(f"Processed {item.name} -> morph_output/", "done")
        except Exception as exc:
            self._append_log(f"Failed {item.name}: {exc}", "error")
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

    def stop(self) -> Dict[str, Any]:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._active = False
        self._config["enabled"] = False
        self._save_config()
        self._append_log("Watch folder stopped", "info")
        return self.status()

    def _append_log(self, message: str, level: str) -> None:
        self._log.append(
            {
                "time": time.strftime("%H:%M:%S"),
                "level": level,
                "message": message,
            }
        )
        if len(self._log) > 100:
            self._log = self._log[-100:]


watch_service = WatchFolderService()
