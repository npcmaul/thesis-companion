from __future__ import annotations

import re
from uuid import uuid4

from backend.app.domain.models import (
    TimelineItem,
    WorkspaceFile,
    WorkspaceState,
    validate_relative_path,
    validate_unique_ids,
)

_SAFE_LATEX_TARGET_RE = re.compile(r"^[A-Za-z0-9_./-]+$")
_BEGIN_MARKER = "% BEGIN TIMELINE_INCLUDES"
_END_MARKER = "% END TIMELINE_INCLUDES"


def validate_reorder_ids(existing_ids: list[str], ordered_ids: list[str]) -> list[str]:
    """Ensure ordered_ids is an exact duplicate-free permutation of existing_ids."""
    cleaned_existing = validate_unique_ids(existing_ids)
    cleaned_ordered = validate_unique_ids(ordered_ids)
    if len(cleaned_ordered) != len(cleaned_existing) or set(cleaned_ordered) != set(
        cleaned_existing
    ):
        raise ValueError(
            "ordered_ids must be an exact permutation of existing timeline item IDs."
        )
    return cleaned_ordered


def _latex_include_target(file_obj: WorkspaceFile) -> str:
    safe_path = validate_relative_path(file_obj.path)
    if not _SAFE_LATEX_TARGET_RE.match(safe_path):
        raise ValueError(f"Unsafe LaTeX include path rejected: {safe_path!r}.")
    if safe_path.lower() == "main.tex":
        raise ValueError("Cannot include root 'main.tex' recursively in timeline.")
    target = safe_path[:-4] if safe_path.lower().endswith(".tex") else safe_path
    if not target or target.endswith("/"):
        raise ValueError(f"LaTeX include target has empty filename stem: {safe_path!r}.")
    return target


def _is_latex_manuscript(item: TimelineItem, file_obj: WorkspaceFile | None) -> bool:
    if not item.include_in_latex or file_obj is None:
        return False
    return file_obj.format_ext.lower() == ".tex" or file_obj.path.lower().endswith(".tex")


def render_timeline_inputs(
    items: list[TimelineItem],
    files_by_id: dict[str, WorkspaceFile],
) -> str:
    """Render deterministic LaTeX \\include{...} directives in Vertical Timeline order."""
    ordered = sorted(items, key=lambda item: (item.position, item.id))
    lines: list[str] = []
    for item in ordered:
        file_obj = files_by_id.get(item.linked_file_id) if item.linked_file_id else None
        if not _is_latex_manuscript(item, file_obj):
            continue
        assert file_obj is not None
        target = _latex_include_target(file_obj)
        lines.append(f"\\include{{{target}}}")
    return "\n".join(lines)


def render_partial_includeonly(
    target_item_id: str,
    items: list[TimelineItem],
    files_by_id: dict[str, WorkspaceFile],
) -> str:
    """Render a smart partial compile \\includeonly{...} directive for a single timeline block."""
    by_id = {item.id: item for item in items}
    item = by_id.get(target_item_id)
    if item is None:
        raise ValueError(f"Timeline item not found: {target_item_id!r}.")
    file_obj = files_by_id.get(item.linked_file_id) if item.linked_file_id else None
    if not _is_latex_manuscript(item, file_obj):
        raise ValueError(
            f"Timeline item {target_item_id!r} is not linked to an includable LaTeX file."
        )
    assert file_obj is not None
    target = _latex_include_target(file_obj)
    return f"\\includeonly{{{target}}}"


def sync_main_tex(ws: WorkspaceState) -> tuple[WorkspaceState, str]:
    """Synchronize root main.tex with current Vertical Timeline LaTeX \\include{} blocks."""
    includes = render_timeline_inputs(ws.timeline, ws.files)
    block = (
        f"{_BEGIN_MARKER}\n{includes}\n{_END_MARKER}"
        if includes
        else f"{_BEGIN_MARKER}\n{_END_MARKER}"
    )

    existing_main: WorkspaceFile | None = None
    for file_obj in ws.files.values():
        if file_obj.path == "main.tex":
            existing_main = file_obj
            break

    if existing_main is None:
        content = (
            "\\documentclass{report}\n"
            "\\begin{document}\n"
            f"{block}\n"
            "\\end{document}\n"
        )
        main_id = "file_main_tex"
        if main_id in ws.files:
            main_id = f"file_main_{uuid4().hex[:8]}"
        main_file = WorkspaceFile(
            id=main_id,
            path="main.tex",
            format_ext=".tex",
            content=content,
        )
    else:
        old = existing_main.content
        start_idx = old.find(_BEGIN_MARKER)
        end_idx = old.find(_END_MARKER)
        if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
            end_pos = end_idx + len(_END_MARKER)
            content = f"{old[:start_idx]}{block}{old[end_pos:]}"
        elif "\\end{document}" in old:
            doc_end = old.rfind("\\end{document}")
            prefix = old[:doc_end].rstrip()
            suffix = old[doc_end:]
            content = f"{prefix}\n{block}\n{suffix}"
        else:
            content = f"{old.rstrip()}\n{block}\n"
        main_file = existing_main.model_copy(update={"content": content})

    new_files = dict(ws.files)
    new_files[main_file.id] = main_file
    return ws.model_copy(update={"files": new_files}), includes
