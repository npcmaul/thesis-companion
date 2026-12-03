from __future__ import annotations

import pytest

from backend.app.adapters.repository import (
    CheckpointNotFoundError,
    InMemoryWorkspaceRepository,
    TenantAccessError,
)
from backend.app.domain.models import CapabilityGroup, CommandEnvelope, PermissionMode
from backend.app.services.command_bus import (
    ApprovalStateError,
    CommandBus,
    InvalidPathError,
)


def test_cross_tenant_command_approve_and_undo_are_blocked() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Tesis A",
        permission_mode=PermissionMode.APPROVE_EDITS,
    )
    bus = CommandBus(repo=repo)
    env = CommandEnvelope(
        command_id="c1",
        workspace_id=ws.id,
        actor="human",
        session_id="s1",
        declared_mode=PermissionMode.APPROVE_EDITS,
        declared_groups=[CapabilityGroup.FILES_WRITE],
        command="fs.create",
        payload={"path": "chapters/ch1.tex", "content": "hi"},
        rationale="create chapter",
    )

    with pytest.raises(TenantAccessError):
        bus.execute(user_id="user_b", envelope=env)

    # Owner queues an approval; intruder cannot resolve it
    pending = bus.execute(user_id="user_a", envelope=env)
    assert pending.approval_id is not None
    with pytest.raises(TenantAccessError):
        bus.resolve_approval("user_b", ws.id, pending.approval_id, approve=True)

    # Owner approves; intruder cannot undo checkpoint
    executed = bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)
    assert executed.checkpoint_id is not None
    with pytest.raises(TenantAccessError):
        bus.undo_checkpoint("user_b", ws.id, executed.checkpoint_id)


def test_path_traversal_is_rejected() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Tesis A",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    bus = CommandBus(repo=repo)
    env = CommandEnvelope(
        command_id="c2",
        workspace_id=ws.id,
        actor="agent",
        session_id="s1",
        declared_mode=PermissionMode.AUTO_PILOT,
        declared_groups=[CapabilityGroup.FILES_WRITE],
        command="fs.create",
        payload={"path": "../secrets.tex", "content": "bad"},
        rationale="traversal attempt",
    )
    with pytest.raises(InvalidPathError):
        bus.execute(user_id="user_a", envelope=env)
    assert repo.get_workspace("user_a", ws.id).files == {}


def test_approve_edits_checkpoint_undo_and_no_double_approval() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Tesis A",
        permission_mode=PermissionMode.APPROVE_EDITS,
    )
    bus = CommandBus(repo=repo)
    env = CommandEnvelope(
        command_id="c3",
        workspace_id=ws.id,
        actor="agent",
        session_id="s1",
        declared_mode=PermissionMode.APPROVE_EDITS,
        declared_groups=[CapabilityGroup.UI_THEME_SETTINGS],
        command="theme.set",
        payload={"theme": "sepia-reading"},
        rationale="Reduce eye strain",
    )
    pending = bus.execute(user_id="user_a", envelope=env)
    assert pending.decision == "pending_approval"
    assert pending.approval_id is not None

    done = bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)
    assert done.decision == "executed"
    assert done.checkpoint_id is not None
    assert done.state_delta
    assert any(op["path"] == "/active_theme" for op in done.state_delta)
    assert repo.get_workspace("user_a", ws.id).active_theme == "sepia-reading"

    # Replaying consumed approval MUST fail with ApprovalStateError (409)
    with pytest.raises(ApprovalStateError):
        bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)

    restored = bus.undo_checkpoint("user_a", ws.id, done.checkpoint_id)
    assert restored.active_theme == "obsidian-dark-warm"
    assert len(repo.list_audit_logs("user_a", ws.id)) >= 3


def test_rejecting_approval_does_not_mutate_and_prevents_replay() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Tesis A",
        permission_mode=PermissionMode.APPROVE_EDITS,
    )
    bus = CommandBus(repo=repo)
    env = CommandEnvelope(
        command_id="c4",
        workspace_id=ws.id,
        actor="agent",
        session_id="s1",
        declared_mode=PermissionMode.APPROVE_EDITS,
        declared_groups=[CapabilityGroup.FILES_WRITE],
        command="fs.create",
        payload={"path": "chapters/01_intro.tex", "content": "Draft"},
        rationale="add intro",
    )
    pending = bus.execute(user_id="user_a", envelope=env)
    assert pending.approval_id is not None

    rejected = bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=False)
    assert rejected.decision == "denied"
    assert repo.get_workspace("user_a", ws.id).files == {}

    with pytest.raises(ApprovalStateError):
        bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)


def test_cross_workspace_checkpoint_undo_is_rejected_without_corruption() -> None:
    repo = InMemoryWorkspaceRepository()
    ws1 = repo.create_workspace(
        owner_id="user_a",
        title="Tesis 1",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    ws2 = repo.create_workspace(
        owner_id="user_a",
        title="Tesis 2",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    bus = CommandBus(repo=repo)
    res1 = bus.execute(
        user_id="user_a",
        envelope=CommandEnvelope(
            command_id="c5",
            workspace_id=ws1.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/a.tex", "content": "A"},
            rationale="ws1 file",
        ),
    )
    assert res1.checkpoint_id is not None

    bus.execute(
        user_id="user_a",
        envelope=CommandEnvelope(
            command_id="c6",
            workspace_id=ws2.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/b.tex", "content": "B"},
            rationale="ws2 file",
        ),
    )

    with pytest.raises(CheckpointNotFoundError):
        bus.undo_checkpoint("user_a", ws2.id, res1.checkpoint_id)

    # ws2 files must remain completely intact
    assert [f.path for f in repo.get_workspace("user_a", ws2.id).files.values()] == [
        "chapters/b.tex"
    ]


def test_delete_in_auto_pilot_pauses_then_deletes_with_checkpoint_on_approval() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Tesis A",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    bus = CommandBus(repo=repo)
    created = bus.execute(
        user_id="user_a",
        envelope=CommandEnvelope(
            command_id="c7",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/01_intro.tex", "content": "Important"},
            rationale="seed",
        ),
    )
    file_id = created.data["file_id"]

    pending_del = bus.execute(
        user_id="user_a",
        envelope=CommandEnvelope(
            command_id="c8",
            workspace_id=ws.id,
            actor="agent",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.WORKSPACE_DELETE],
            command="fs.delete",
            payload={"file_id": file_id},
            rationale="delete file",
        ),
    )
    assert pending_del.decision == "pending_approval"
    assert pending_del.approval_id is not None
    assert file_id in repo.get_workspace("user_a", ws.id).files

    confirmed = bus.resolve_approval("user_a", ws.id, pending_del.approval_id, approve=True)
    assert confirmed.decision == "executed"
    assert confirmed.checkpoint_id is not None
    assert file_id not in repo.get_workspace("user_a", ws.id).files

    # 1-Click Undo brings the deleted file right back!
    restored = bus.undo_checkpoint("user_a", ws.id, confirmed.checkpoint_id)
    assert file_id in restored.files
    assert restored.files[file_id].content == "Important"


def test_denied_command_records_audit_log() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Locked Tesis",
        permission_mode=PermissionMode.READ_ONLY,
    )
    bus = CommandBus(repo=repo)
    res = bus.execute(
        user_id="user_a",
        envelope=CommandEnvelope(
            command_id="c9",
            workspace_id=ws.id,
            actor="agent",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/x.tex", "content": "nope"},
            rationale="escalation attempt",
        ),
    )
    assert res.decision == "denied"
    logs = repo.list_audit_logs("user_a", ws.id)
    assert len(logs) == 1
    assert logs[0].decision == "denied"
    assert logs[0].effective_mode == PermissionMode.READ_ONLY
