from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ALLOWED_BIBTEX_ENTRY_TYPES: frozenset[str] = frozenset(
    {
        "article",
        "book",
        "booklet",
        "conference",
        "inbook",
        "incollection",
        "inproceedings",
        "manual",
        "mastersthesis",
        "misc",
        "phdthesis",
        "proceedings",
        "techreport",
        "unpublished",
    }
)


class InvalidPathError(ValueError):
    """Raised when a workspace-relative file path violates path safety invariants."""


class ResourceNotFoundError(LookupError):
    """Raised when a referenced file, timeline block, or library entry does not exist."""


def validate_relative_path(raw_path: str) -> str:
    """Validate and normalize a workspace-relative POSIX file path.

    Rejects empty paths, control characters, Windows drive prefixes, backslashes,
    leading/trailing slashes, empty path segments, `.`, and `..` traversal segments.
    """
    if not isinstance(raw_path, str):
        raise InvalidPathError("Path must be a string.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_path):
        raise InvalidPathError("Path contains forbidden control character.")
    if "\\" in raw_path:
        raise InvalidPathError("Backslashes are forbidden in workspace paths.")
    stripped = raw_path.strip()
    if not stripped or stripped != raw_path:
        raise InvalidPathError("Path must be non-empty with no surrounding whitespace.")
    if raw_path.startswith("/") or raw_path.endswith("/"):
        raise InvalidPathError("Path must be relative with no leading or trailing slash.")

    segments = raw_path.split("/")
    if ":" in segments[0]:
        raise InvalidPathError("Drive prefixes or colons in root segment are forbidden.")
    for segment in segments:
        if not segment:
            raise InvalidPathError("Path must not contain empty segments.")
        if segment in {".", ".."}:
            raise InvalidPathError(f"Unsafe path segment rejected: {segment!r}.")
    return raw_path


def validate_unique_ids(ids: list[str]) -> list[str]:
    """Validate a list of identifiers has no blank or duplicate entries."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for item_id in ids:
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValueError("Identifier list contains an empty identifier.")
        if item_id in seen:
            raise ValueError(f"Identifier list contains duplicate id: {item_id!r}.")
        seen.add(item_id)
        cleaned.append(item_id)
    return cleaned


class PermissionMode(StrEnum):
    READ_ONLY = "read_only"
    APPROVE_EDITS = "approve_edits"
    AUTO_PILOT = "auto_pilot"


class CapabilityGroup(StrEnum):
    WORKSPACE_READ = "workspace.read"
    LIBRARY_READ = "library.read"
    FILES_WRITE = "files.write"
    TIMELINE_WRITE = "timeline.write"
    UI_THEME_SETTINGS = "ui.theme_settings"
    COMPILER_RUN = "compiler.run"
    WORKSPACE_DELETE = "workspace.delete"


class CompanionState(StrEnum):
    IDLE = "idle"
    THINKING = "thinking"
    EXECUTING = "executing"
    WAITING_APPROVAL = "waiting_approval"
    DONE = "done"


class CitationStyle(StrEnum):
    APA7 = "apa7"
    IEEE = "ieee"
    CHICAGO = "chicago"
    HARVARD = "harvard"
    CUSTOM_CSL = "custom_csl"


class CommandDecision(StrEnum):
    EXECUTED = "executed"
    PENDING_APPROVAL = "pending_approval"
    DENIED = "denied"


Actor = Literal["human", "agent"]
TimelineKind = Literal["manuscript", "pdf", "notes", "appendix"]
LibrarySource = Literal["upload", "openalex", "zotero", "manual"]


def _non_blank(value: str, field_name: str) -> str:
    if not value.strip():
        raise ValueError(f"{field_name} must be non-empty.")
    return value


def _utc_now() -> datetime:
    return datetime.now(UTC)


class WorkspaceFile(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    path: str
    format_ext: str = ".tex"
    content: str = ""

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        return _non_blank(value, "id")

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        return validate_relative_path(value)


class TimelineItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    position: int = Field(ge=0)
    linked_file_id: str | None = None
    kind: TimelineKind = "manuscript"
    include_in_latex: bool = True

    @field_validator("id", "title")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        return _non_blank(value, "timeline field")


class LibraryItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    source: LibrarySource = "upload"
    doi: str | None = None
    cite_key: str = ""
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    venue: str = ""
    url: str | None = None
    entry_type: str = "article"

    @field_validator("id", "title")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        return _non_blank(value, "library field")

    @field_validator("entry_type")
    @classmethod
    def _validate_entry_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ALLOWED_BIBTEX_ENTRY_TYPES:
            raise ValueError(f"Unsupported BibTeX entry_type: {value!r}.")
        return normalized


class WorkspaceState(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    owner_id: str
    title: str
    permission_mode: PermissionMode = PermissionMode.APPROVE_EDITS
    citation_style: CitationStyle = CitationStyle.APA7
    active_theme: str = "obsidian-dark-warm"
    companion_character: str = "muse-nova"
    ui_layout: dict[str, Any] = Field(default_factory=dict)
    files: dict[str, WorkspaceFile] = Field(default_factory=dict)
    timeline: list[TimelineItem] = Field(default_factory=list)
    library: list[LibraryItem] = Field(default_factory=list)
    compiler_logs: list[str] = Field(default_factory=list)

    @field_validator("id", "owner_id", "title")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        return _non_blank(value, "workspace field")


class Checkpoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    workspace_id: str
    command_id: str
    capability_group: CapabilityGroup | None = None
    created_at: datetime = Field(default_factory=_utc_now)
    snapshot: WorkspaceState


class CommandEnvelope(BaseModel):
    model_config = ConfigDict(frozen=True)

    command_id: str
    workspace_id: str
    actor: Actor
    session_id: str
    declared_mode: PermissionMode
    declared_groups: list[CapabilityGroup]
    command: str
    payload: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""

    @field_validator("command_id", "workspace_id", "session_id", "command")
    @classmethod
    def _validate_non_blank(cls, value: str) -> str:
        return _non_blank(value, "command envelope field")


class PendingApproval(BaseModel):
    model_config = ConfigDict(frozen=True)

    approval_id: str
    workspace_id: str
    requested_by_user_id: str
    envelope: CommandEnvelope
    capability_group: CapabilityGroup
    effective_mode: PermissionMode
    diff_preview: dict[str, Any] = Field(default_factory=dict)
    status: Literal["pending", "approved", "rejected"] = "pending"
    created_at: datetime = Field(default_factory=_utc_now)

    @model_validator(mode="after")
    def _validate_workspace_binding(self) -> PendingApproval:
        if self.envelope.workspace_id != self.workspace_id:
            raise ValueError("PendingApproval envelope.workspace_id must match workspace_id.")
        return self


class AuditEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    workspace_id: str
    user_id: str
    actor: Actor
    command_id: str
    command: str
    capability_group: CapabilityGroup | None
    effective_mode: PermissionMode
    decision: CommandDecision
    reason: str
    checkpoint_id: str | None = None
    approval_id: str | None = None
    created_at: datetime = Field(default_factory=_utc_now)


class CommandResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    command_id: str
    workspace_id: str
    decision: CommandDecision
    reason: str
    capability_group: CapabilityGroup | None = None
    approval_id: str | None = None
    checkpoint_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    state_delta: list[dict[str, Any]] = Field(default_factory=list)


class AgUiEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: str
    workspace_id: str
    event_type: Literal[
        "STATE_SNAPSHOT",
        "STATE_DELTA",
        "COMPANION_STATE",
        "APPROVAL_REQUIRED",
        "APPROVAL_RESOLVED",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utc_now)

    @field_validator("event_id")
    @classmethod
    def _validate_event_id(cls, value: str) -> str:
        if not value.strip() or "\r" in value or "\n" in value:
            raise ValueError("event_id must be non-empty without CR/LF characters.")
        return value
