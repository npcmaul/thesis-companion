from __future__ import annotations

import json
import zipfile
from io import BytesIO

from backend.app.domain.models import CitationStyle, WorkspaceState, validate_relative_path
from backend.app.services.auto_dafpus import build_strict_cited_dafpus
from backend.app.services.timeline_latex import sync_main_tex

_FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
RESERVED_BUNDLE_FILENAMES: frozenset[str] = frozenset({"references.bib", "manifest.json"})


def is_reserved_bundle_path(rel_path: str) -> bool:
    """Return True if rel_path collides case-insensitively with reserved bundle outputs."""
    lower = rel_path.lower()
    for reserved in RESERVED_BUNDLE_FILENAMES:
        if lower == reserved or lower.startswith(f"{reserved}/"):
            return True
    return False


def ordered_manuscript_tex_contents(ws: WorkspaceState) -> list[str]:
    """Return manuscript .tex contents in Vertical Timeline order, excluding non-LaTeX items."""
    seen_ids: set[str] = set()
    contents: list[str] = []

    for item in sorted(ws.timeline, key=lambda t: (t.position, t.id)):
        if item.linked_file_id is None:
            continue
        if not item.include_in_latex:
            seen_ids.add(item.linked_file_id)
            continue
        file_obj = ws.files.get(item.linked_file_id)
        if file_obj is None:
            continue
        if file_obj.format_ext.lower() == ".tex" or file_obj.path.lower().endswith(".tex"):
            contents.append(file_obj.content)
            seen_ids.add(file_obj.id)

    for file_obj in sorted(ws.files.values(), key=lambda f: f.path):
        if file_obj.id in seen_ids:
            continue
        if file_obj.path.lower() == "main.tex":
            continue
        if file_obj.format_ext.lower() == ".tex" or file_obj.path.lower().endswith(".tex"):
            contents.append(file_obj.content)
            seen_ids.add(file_obj.id)

    return contents


def _write_deterministic_entry(zf: zipfile.ZipFile, arcname: str, data: bytes) -> None:
    safe_name = validate_relative_path(arcname)
    info = zipfile.ZipInfo(filename=safe_name, date_time=_FIXED_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def build_manuscript_zip_bundle(
    ws: WorkspaceState,
    *,
    style: CitationStyle | None = None,
) -> bytes:
    """Build a deterministic 1-click .zip bundle with synced main.tex & Strict Cited-Only .bib."""
    synced_ws, _ = sync_main_tex(ws)
    effective_style = style or synced_ws.citation_style
    tex_contents = ordered_manuscript_tex_contents(synced_ws)
    dafpus = build_strict_cited_dafpus(
        synced_ws.library,
        tex_contents,
        style=effective_style,
    )

    excluded_file_ids = {
        item.linked_file_id
        for item in synced_ws.timeline
        if item.linked_file_id is not None and not item.include_in_latex
    }

    entries: dict[str, bytes] = {}
    for file_obj in sorted(synced_ws.files.values(), key=lambda f: f.path):
        if file_obj.id in excluded_file_ids:
            continue
        safe_path = validate_relative_path(file_obj.path)
        if is_reserved_bundle_path(safe_path):
            continue
        entries[safe_path] = file_obj.content.encode("utf-8")

    entries["references.bib"] = (dafpus.bibtex + ("\n" if dafpus.bibtex else "")).encode("utf-8")

    manifest = {
        "workspace_id": synced_ws.id,
        "title": synced_ws.title,
        "citation_style": effective_style.value,
        "cited_keys": [item.cite_key for item in dafpus.cited_items],
        "uncited_keys": dafpus.uncited_keys,
        "missing_keys": dafpus.missing_keys,
        "files": sorted(set(entries.keys()) | {"manifest.json"}),
    }
    entries["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(
        "utf-8"
    )

    buf = BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname in sorted(entries.keys()):
            _write_deterministic_entry(zf, arcname, entries[arcname])
    return buf.getvalue()
