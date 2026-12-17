"""Saved personal recipes (multi-step workflow chains)."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Dict, List

from morph.config import RECIPES_FILE, ensure_dirs
from morph.tools.base import JobContext, ToolError, ToolResult

BUILTIN_RECIPES: List[Dict[str, Any]] = [
    {
        "id": "portal-upload-pdf",
        "name": "Portal Upload PDF",
        "description": "Merge PDFs, normalize to A4, strip metadata, and compress under 2 MB.",
        "accepted_exts": [".pdf"],
        "builtin": True,
        "steps": [
            {"tool_id": "pdf_merge", "options": {}},
            {"tool_id": "pdf_normalize", "options": {"page_size": "A4"}},
            {"tool_id": "pdf_metadata", "options": {"action": "strip"}},
            {"tool_id": "pdf_compress", "options": {"mode": "target", "target_kb": 1950}},
        ],
    },
    {
        "id": "shareable-photo",
        "name": "Shareable Photo",
        "description": "Strip EXIF/GPS metadata, resize to max 1920 px, and convert to WebP (82%).",
        "accepted_exts": [".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tiff"],
        "builtin": True,
        "steps": [
            {"tool_id": "remove_metadata", "options": {}},
            {"tool_id": "image_resize", "options": {"preset": "max_1920", "mode": "fit"}},
            {"tool_id": "image_convert", "options": {"target_format": "webp", "quality": 82}},
        ],
    },
    {
        "id": "print-ready-slides",
        "name": "Print-Ready Slides (PDF)",
        "description": "Convert PDF to grayscale ink-saver and arrange 2 pages per sheet.",
        "accepted_exts": [".pdf"],
        "builtin": True,
        "steps": [
            {"tool_id": "pdf_grayscale", "options": {"mode": "grayscale"}},
            {"tool_id": "pdf_nup", "options": {"pages_per_sheet": "2"}},
        ],
    },
    {
        "id": "clean-scan-pdf",
        "name": "Clean Scan to Compact PDF",
        "description": "Enhance phone photos into a PDF and compress for sharing.",
        "accepted_exts": [".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"],
        "builtin": True,
        "steps": [
            {"tool_id": "pdf_scan", "options": {"enhance": True}},
            {"tool_id": "pdf_compress", "options": {"mode": "medium"}},
        ],
    },
]


def load_recipes() -> List[Dict[str, Any]]:
    ensure_dirs()
    custom: List[Dict[str, Any]] = []
    if RECIPES_FILE.exists():
        try:
            custom = json.loads(RECIPES_FILE.read_text(encoding="utf-8"))
        except Exception:
            custom = []
    return BUILTIN_RECIPES + custom


def save_custom_recipe(recipe: Dict[str, Any]) -> Dict[str, Any]:
    ensure_dirs()
    custom: List[Dict[str, Any]] = []
    if RECIPES_FILE.exists():
        try:
            custom = json.loads(RECIPES_FILE.read_text(encoding="utf-8"))
        except Exception:
            custom = []
    new_recipe = {
        "id": recipe.get("id") or f"custom-{uuid.uuid4().hex[:8]}",
        "name": str(recipe.get("name", "Custom Recipe")).strip() or "Custom Recipe",
        "description": str(recipe.get("description", "")).strip(),
        "accepted_exts": recipe.get("accepted_exts") or ["*"],
        "builtin": False,
        "steps": recipe.get("steps") or [],
    }
    if not new_recipe["steps"]:
        raise ToolError("Recipe needs at least one step.", "Add at least one tool step before saving.")
    custom = [r for r in custom if r.get("id") != new_recipe["id"]]
    custom.append(new_recipe)
    RECIPES_FILE.write_text(json.dumps(custom, indent=2), encoding="utf-8")
    return new_recipe


def delete_custom_recipe(recipe_id: str) -> bool:
    ensure_dirs()
    if not RECIPES_FILE.exists():
        return False
    try:
        custom = json.loads(RECIPES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return False
    filtered = [r for r in custom if r.get("id") != recipe_id]
    if len(filtered) == len(custom):
        return False
    RECIPES_FILE.write_text(json.dumps(filtered, indent=2), encoding="utf-8")
    return True


def run_recipe(
    recipe_id: str,
    input_paths: List[Path],
    ctx: JobContext,
    get_tool_fn,
) -> ToolResult:
    recipes = {r["id"]: r for r in load_recipes()}
    recipe = recipes.get(recipe_id)
    if not recipe:
        raise ToolError(f"Recipe '{recipe_id}' not found.", "Select an existing recipe from the Recipes panel.")

    steps = recipe.get("steps", [])
    current_paths = list(input_paths)
    summaries: List[str] = []

    for idx, step in enumerate(steps):
        ctx.check_cancelled()
        tool_id = step["tool_id"]
        tool = get_tool_fn(tool_id)
        if not tool or not tool.handler:
            raise ToolError(f"Step {idx + 1} tool '{tool_id}' is unavailable.", "Update the recipe steps.")
        # Skip merge when only 1 PDF is supplied
        if tool_id == "pdf_merge" and len(current_paths) == 1:
            summaries.append("Single PDF — skipped merge")
            continue

        base_pct = int((idx / max(len(steps), 1)) * 95)
        ctx.progress(base_pct, f"Step {idx + 1}/{len(steps)}: {tool.name}...")

        step_dir = ctx.work_dir / f"step_{idx + 1}_{tool_id}"
        step_dir.mkdir(parents=True, exist_ok=True)
        step_ctx = JobContext(
            job_id=ctx.job_id,
            work_dir=step_dir,
            on_progress=lambda p, m, b=base_pct, span=int(95 / max(len(steps), 1)): ctx.progress(
                b + int(p * span / 100), m
            ),
            cancel_event=ctx._cancel_event,
        )
        res = tool.handler(current_paths, step.get("options", {}), step_ctx)
        current_paths = res.output_paths
        if res.summary:
            summaries.append(f"{tool.name}: {res.summary}")

    return ToolResult(
        output_paths=current_paths,
        summary=" -> ".join(summaries) if summaries else f"Completed recipe {recipe['name']}.",
    )
