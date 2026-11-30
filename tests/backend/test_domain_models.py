from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.app.domain.models import (
    AgUiEvent,
    AuditEntry,
    CapabilityGroup,
    Checkpoint,
    CitationStyle,
    CommandDecision,
    CommandEnvelope,
    CommandResult,
    CompanionState,
    InvalidPathError,
    LibraryItem,
    PermissionMode,
    TimelineItem,
    WorkspaceFile,
    WorkspaceState,
    validate_relative_path,
    validate_unique_ids,
)


def test_capability_groups_and_defaults() -> None:
    assert len(list(CapabilityGroup)) == 7
    assert {g.value for g in CapabilityGroup} == {
        "workspace.read",
        "library.read",
        "files.write",
        "timeline.write",
        "ui.theme_settings",
        "compiler.run",
        "workspace.delete",
    }
    assert {m.value for m in PermissionMode} == {
        "read_only",
        "approve_edits",
        "auto_pilot",
    }
    assert {s.value for s in CompanionState} == {
        "idle",
        "thinking",
        "executing",
        "waiting_approval",
        "done",
    }
    assert {c.value for c in CitationStyle} == {
        "apa7",
        "ieee",
        "chicago",
        "harvard",
        "custom_csl",
    }
    assert CitationStyle.APA7.value == "apa7"

    env = CommandEnvelope(
        command_id="cmd_1",
        workspace_id="ws_1",
        actor="agent",
        session_id="sess_1",
        declared_mode=PermissionMode.READ_ONLY,
        declared_groups=[CapabilityGroup.WORKSPACE_READ],
        command="fs.list",
        payload={},
        rationale="Inspect workspace tree",
    )
    assert env.actor == "agent"
    assert env.command == "fs.list"


def test_workspace_state_defaults_and_immutability() -> None:
    ws = WorkspaceState(id="ws_1", owner_id="user_a", title="Skripsi AI")
    assert ws.citation_style == CitationStyle.APA7
    assert ws.active_theme == "obsidian-dark-warm"
    assert ws.companion_character == "muse-nova"
    assert ws.permission_mode == PermissionMode.APPROVE_EDITS
    assert ws.files == {}
    assert ws.timeline == []
    assert ws.library == []

    with pytest.raises(ValidationError):
        ws.title = "Mutated"  # type: ignore[misc]


def test_command_envelope_rejects_invalid_actor_or_blank_ids() -> None:
    with pytest.raises(ValidationError):
        CommandEnvelope(
            command_id="cmd_1",
            workspace_id="ws_1",
            actor="superuser",  # type: ignore[arg-type]
            session_id="sess_1",
            declared_mode=PermissionMode.READ_ONLY,
            declared_groups=[CapabilityGroup.WORKSPACE_READ],
            command="fs.list",
            payload={},
            rationale="Invalid actor",
        )

    with pytest.raises(ValidationError):
        CommandEnvelope(
            command_id="   ",
            workspace_id="ws_1",
            actor="human",
            session_id="sess_1",
            declared_mode=PermissionMode.READ_ONLY,
            declared_groups=[CapabilityGroup.WORKSPACE_READ],
            command="fs.list",
            payload={},
            rationale="Blank command_id",
        )


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "../secrets.tex",
        "chapters/../../etc/passwd",
        "/etc/passwd",
        "\\windows\\system.tex",
        "chapters/ch1.tex\x00.pdf",
        "./chapters/ch1.tex",
        "chapters//ch1.tex",
        "chapters/.",
    ],
)
def test_validate_relative_path_rejects_unsafe_paths(bad_path: str) -> None:
    with pytest.raises(InvalidPathError):
        validate_relative_path(bad_path)


def test_validate_relative_path_accepts_clean_paths() -> None:
    assert validate_relative_path("chapters/01_intro.tex") == "chapters/01_intro.tex"
    assert validate_relative_path("main.tex") == "main.tex"
    assert validate_relative_path("library/vaswani2017.pdf") == "library/vaswani2017.pdf"


def test_validate_unique_ids_rejects_duplicates_and_blanks() -> None:
    assert validate_unique_ids(["t1", "t2", "t3"]) == ["t1", "t2", "t3"]
    with pytest.raises(ValueError, match="duplicate"):
        validate_unique_ids(["t1", "t2", "t1"])
    with pytest.raises(ValueError, match="empty"):
        validate_unique_ids(["t1", "  "])


def test_supporting_domain_models_roundtrip() -> None:
    wf = WorkspaceFile(id="f1", path="chapters/01_intro.tex", format_ext=".tex", content="Hello")
    ti = TimelineItem(
        id="t1",
        title="Bab 1",
        position=0,
        linked_file_id=wf.id,
        kind="manuscript",
        include_in_latex=True,
    )
    li = LibraryItem(
        id="l1",
        source="upload",
        doi=None,
        cite_key="santoso2025",
        title="Judul",
        authors=["Budi Santoso"],
        year=2025,
        venue="Jurnal",
    )
    ws = WorkspaceState(
        id="ws_1",
        owner_id="user_a",
        title="Tesis",
        files={wf.id: wf},
        timeline=[ti],
        library=[li],
    )
    cp = Checkpoint(id="cp_1", workspace_id=ws.id, command_id="cmd_1", snapshot=ws)
    audit = AuditEntry(
        id="aud_1",
        workspace_id=ws.id,
        user_id="user_a",
        actor="agent",
        command_id="cmd_1",
        command="fs.list",
        capability_group=CapabilityGroup.WORKSPACE_READ,
        effective_mode=PermissionMode.READ_ONLY,
        decision=CommandDecision.EXECUTED,
        reason="Allowed",
    )
    res = CommandResult(
        command_id="cmd_1",
        workspace_id=ws.id,
        decision=CommandDecision.EXECUTED,
        reason="ok",
    )
    ev = AgUiEvent(
        event_id="ev_1",
        workspace_id=ws.id,
        event_type="COMPANION_STATE",
        payload={"state": CompanionState.IDLE.value},
    )
    assert cp.snapshot.files["f1"].path == "chapters/01_intro.tex"
    assert audit.decision == CommandDecision.EXECUTED
    assert res.decision == CommandDecision.EXECUTED
    assert ev.event_type == "COMPANION_STATE"
