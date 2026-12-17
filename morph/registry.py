"""Central tool registry with automatic availability and file-type matching."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from morph.capabilities import check_requirements
from morph.tools import images, media, office, pdf_compress, pdf_convert, pdf_edit, pdf_organize, pdf_security, utilities
from morph.tools.base import ToolSpec

ALL_TOOLS: List[ToolSpec] = (
    pdf_organize.TOOLS
    + pdf_compress.TOOLS
    + pdf_convert.TOOLS
    + pdf_edit.TOOLS
    + pdf_security.TOOLS
    + office.TOOLS
    + images.TOOLS
    + media.TOOLS
    + utilities.TOOLS
)

TOOLS_BY_ID: Dict[str, ToolSpec] = {t.id: t for t in ALL_TOOLS}


def get_tool(tool_id: str) -> Optional[ToolSpec]:
    return TOOLS_BY_ID.get(tool_id)


def serialize_tool(t: ToolSpec) -> Dict[str, Any]:
    ready, missing = check_requirements(
        required_python=t.required_python,
        required_binaries=t.required_binaries,
        any_binaries=t.any_binaries,
        any_python=t.any_python,
    )
    return {
        "id": t.id,
        "name": t.name,
        "group": t.group,
        "description": t.description,
        "action_label": t.action_label,
        "accepted_exts": list(t.accepted_exts),
        "min_files": t.min_files,
        "max_files": t.max_files,
        "ui_mode": t.ui_mode,
        "options": [o.to_dict() for o in t.options],
        "ready": ready,
        "missing": missing,
    }


def list_tools() -> List[Dict[str, Any]]:
    return [serialize_tool(t) for t in ALL_TOOLS]
