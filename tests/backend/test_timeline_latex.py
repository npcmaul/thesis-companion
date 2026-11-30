from __future__ import annotations

import pytest

from backend.app.adapters.repository import InMemoryWorkspaceRepository
from backend.app.domain.models import (
    CapabilityGroup,
    CommandEnvelope,
    PermissionMode,
    TimelineItem,
    WorkspaceFile,
)
from backend.app.services.command_bus import CommandBus
from backend.app.services.timeline_latex import (
    render_partial_includeonly,
    render_timeline_inputs,
    validate_reorder_ids,
)


def test_timeline_syncs_only_latex_manuscript_items_and_skips_pdfs() -> None:
    files = {
        "f1": WorkspaceFile(
            id="f1",
            path="chapters/01_intro.tex",
            format_ext=".tex",
            content="Intro",
        ),
        "f2": WorkspaceFile(
            id="f2",
            path="library/vaswani2017.pdf",
            format_ext=".pdf",
            content="",
        ),
        "f3": WorkspaceFile(
            id="f3",
            path="chapters/02_method.tex",
            format_ext=".tex",
            content="Method",
        ),
    }
    items = [
        TimelineItem(
            id="t3",
            title="Bab 2",
            position=2,
            linked_file_id="f3",
            kind="manuscript",
            include_in_latex=True,
        ),
        TimelineItem(
            id="t2",
            title="Vaswani PDF",
            position=1,
            linked_file_id="f2",
            kind="pdf",
            include_in_latex=False,
        ),
        TimelineItem(
            id="t1",
            title="Bab 1",
            position=0,
            linked_file_id="f1",
            kind="manuscript",
            include_in_latex=True,
        ),
    ]
    assert (
        render_timeline_inputs(items, files)
        == "\\include{chapters/01_intro}\n\\include{chapters/02_method}"
    )
    assert render_partial_includeonly("t3", items, files) == "\\includeonly{chapters/02_method}"


def test_partial_includeonly_rejects_non_latex_or_unknown_target() -> None:
    files = {
        "f2": WorkspaceFile(
            id="f2",
            path="library/vaswani2017.pdf",
            format_ext=".pdf",
            content="",
        ),
    }
    items = [
        TimelineItem(
            id="t2",
            title="Vaswani PDF",
            position=0,
            linked_file_id="f2",
            kind="pdf",
            include_in_latex=False,
        ),
    ]
    with pytest.raises(ValueError):
        render_partial_includeonly("t2", items, files)
    with pytest.raises(ValueError):
        render_partial_includeonly("missing_id", items, files)


def test_duplicate_or_missing_reorder_ids_rejected() -> None:
    assert validate_reorder_ids(["t1", "t2"], ["t2", "t1"]) == ["t2", "t1"]
    with pytest.raises(ValueError):
        validate_reorder_ids(["t1", "t2"], ["t1", "t1"])
    with pytest.raises(ValueError):
        validate_reorder_ids(["t1", "t2"], ["t1"])
    with pytest.raises(ValueError):
        validate_reorder_ids(["t1", "t2"], ["t1", "t3"])


def test_latex_injection_characters_in_path_rejected() -> None:
    files = {
        "f1": WorkspaceFile(
            id="f1",
            path="chapters/01_{evil}.tex",
            format_ext=".tex",
            content="",
        ),
    }
    items = [
        TimelineItem(
            id="t1",
            title="Bab 1",
            position=0,
            linked_file_id="f1",
            kind="manuscript",
            include_in_latex=True,
        ),
    ]
    with pytest.raises(ValueError):
        render_timeline_inputs(items, files)


def test_command_bus_timeline_reorder_syncs_latex_includes_and_supports_undo() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Skripsi",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    bus = CommandBus(repo=repo)

    f1 = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c1",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/01_intro.tex", "content": "Intro"},
            rationale="ch1",
        ),
    ).data["file_id"]
    f2 = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c2",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/02_method.tex", "content": "Method"},
            rationale="ch2",
        ),
    ).data["file_id"]

    t1 = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c3",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.TIMELINE_WRITE],
            command="timeline.add",
            payload={"title": "Bab 1", "linked_file_id": f1},
            rationale="add t1",
        ),
    ).data["item_id"]
    t2 = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c4",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.TIMELINE_WRITE],
            command="timeline.add",
            payload={"title": "Bab 2", "linked_file_id": f2},
            rationale="add t2",
        ),
    ).data["item_id"]

    reordered = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c5",
            workspace_id=ws.id,
            actor="agent",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.TIMELINE_WRITE],
            command="timeline.reorder",
            payload={"ordered_ids": [t2, t1]},
            rationale="swap chapter order",
        ),
    )
    assert reordered.decision == "executed"
    assert (
        reordered.data["latex_includes"]
        == "\\include{chapters/02_method}\n\\include{chapters/01_intro}"
    )

    # main.tex is automatically kept in sync
    state = repo.get_workspace("user_a", ws.id)
    main_files = [f for f in state.files.values() if f.path == "main.tex"]
    assert len(main_files) == 1
    assert "\\include{chapters/02_method}\n\\include{chapters/01_intro}" in main_files[0].content

    # Duplicate reorder fails cleanly
    with pytest.raises(ValueError):
        bus.execute(
            "user_a",
            CommandEnvelope(
                command_id="c6",
                workspace_id=ws.id,
                actor="agent",
                session_id="s1",
                declared_mode=PermissionMode.AUTO_PILOT,
                declared_groups=[CapabilityGroup.TIMELINE_WRITE],
                command="timeline.reorder",
                payload={"ordered_ids": [t1, t1]},
                rationale="duplicate",
            ),
        )
