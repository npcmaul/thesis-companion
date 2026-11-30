from __future__ import annotations

from typing import Protocol
from uuid import uuid4

from backend.app.domain.models import (
    AuditEntry,
    Checkpoint,
    CitationStyle,
    PendingApproval,
    PermissionMode,
    WorkspaceState,
)


class TenantAccessError(PermissionError):
    """Raised when a user accesses a workspace they do not own (or that does not exist)."""


class CheckpointNotFoundError(ValueError):
    """Raised when a checkpoint does not exist within the specified workspace."""


class WorkspaceRepository(Protocol):
    def create_workspace(
        self,
        owner_id: str,
        title: str,
        *,
        permission_mode: PermissionMode = PermissionMode.APPROVE_EDITS,
        citation_style: CitationStyle = CitationStyle.APA7,
    ) -> WorkspaceState: ...

    def get_workspace(self, user_id: str, workspace_id: str) -> WorkspaceState: ...

    def list_workspaces(self, user_id: str) -> list[WorkspaceState]: ...

    def save_workspace(self, user_id: str, state: WorkspaceState) -> WorkspaceState: ...

    def create_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        command_id: str,
        snapshot: WorkspaceState,
    ) -> Checkpoint: ...

    def list_checkpoints(self, user_id: str, workspace_id: str) -> list[Checkpoint]: ...

    def restore_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> WorkspaceState: ...

    def save_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval: ...

    def get_pending_approval(
        self,
        user_id: str,
        workspace_id: str,
        approval_id: str,
    ) -> PendingApproval | None: ...

    def update_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval: ...

    def list_pending_approvals(
        self,
        user_id: str,
        workspace_id: str,
    ) -> list[PendingApproval]: ...

    def append_audit(self, user_id: str, entry: AuditEntry) -> AuditEntry: ...

    def list_audit_logs(self, user_id: str, workspace_id: str) -> list[AuditEntry]: ...


class InMemoryWorkspaceRepository:
    """Thread-safe-in-design deterministic in-memory repository with strict tenant isolation."""

    def __init__(self) -> None:
        self._workspaces: dict[str, WorkspaceState] = {}
        self._checkpoints: dict[str, dict[str, Checkpoint]] = {}
        self._approvals: dict[str, dict[str, PendingApproval]] = {}
        self._audits: dict[str, list[AuditEntry]] = {}

    def _assert_owner(self, user_id: str, workspace_id: str) -> WorkspaceState:
        ws = self._workspaces.get(workspace_id)
        if ws is None or ws.owner_id != user_id:
            raise TenantAccessError("Workspace access denied for tenant.")
        return ws

    def create_workspace(
        self,
        owner_id: str,
        title: str,
        *,
        permission_mode: PermissionMode = PermissionMode.APPROVE_EDITS,
        citation_style: CitationStyle = CitationStyle.APA7,
    ) -> WorkspaceState:
        ws_id = f"ws_{uuid4().hex[:12]}"
        ws = WorkspaceState(
            id=ws_id,
            owner_id=owner_id,
            title=title,
            permission_mode=permission_mode,
            citation_style=citation_style,
        )
        self._workspaces[ws_id] = ws
        self._checkpoints[ws_id] = {}
        self._approvals[ws_id] = {}
        self._audits[ws_id] = []
        return ws

    def get_workspace(self, user_id: str, workspace_id: str) -> WorkspaceState:
        return self._assert_owner(user_id, workspace_id)

    def list_workspaces(self, user_id: str) -> list[WorkspaceState]:
        return [ws for ws in self._workspaces.values() if ws.owner_id == user_id]

    def save_workspace(self, user_id: str, state: WorkspaceState) -> WorkspaceState:
        current = self._assert_owner(user_id, state.id)
        if state.owner_id != current.owner_id:
            raise TenantAccessError("Cannot reassign workspace ownership.")
        self._workspaces[state.id] = state
        return state

    def create_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        command_id: str,
        snapshot: WorkspaceState,
    ) -> Checkpoint:
        self._assert_owner(user_id, workspace_id)
        if snapshot.id != workspace_id:
            raise TenantAccessError("Checkpoint snapshot workspace_id mismatch.")
        cp_id = f"cp_{uuid4().hex[:12]}"
        cp = Checkpoint(
            id=cp_id,
            workspace_id=workspace_id,
            command_id=command_id,
            snapshot=snapshot.model_copy(deep=True),
        )
        self._checkpoints[workspace_id][cp_id] = cp
        return cp

    def list_checkpoints(self, user_id: str, workspace_id: str) -> list[Checkpoint]:
        self._assert_owner(user_id, workspace_id)
        return list(self._checkpoints[workspace_id].values())

    def restore_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> WorkspaceState:
        self._assert_owner(user_id, workspace_id)
        cp = self._checkpoints[workspace_id].get(checkpoint_id)
        if cp is None or cp.workspace_id != workspace_id:
            raise CheckpointNotFoundError(
                f"Checkpoint {checkpoint_id!r} not found in workspace {workspace_id!r}."
            )
        restored = cp.snapshot.model_copy(deep=True)
        self._workspaces[workspace_id] = restored
        return restored

    def save_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval:
        self._assert_owner(user_id, approval.workspace_id)
        self._approvals[approval.workspace_id][approval.approval_id] = approval
        return approval

    def get_pending_approval(
        self,
        user_id: str,
        workspace_id: str,
        approval_id: str,
    ) -> PendingApproval | None:
        self._assert_owner(user_id, workspace_id)
        return self._approvals[workspace_id].get(approval_id)

    def update_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval:
        self._assert_owner(user_id, approval.workspace_id)
        self._approvals[approval.workspace_id][approval.approval_id] = approval
        return approval

    def list_pending_approvals(
        self,
        user_id: str,
        workspace_id: str,
    ) -> list[PendingApproval]:
        self._assert_owner(user_id, workspace_id)
        return list(self._approvals[workspace_id].values())

    def append_audit(self, user_id: str, entry: AuditEntry) -> AuditEntry:
        self._assert_owner(user_id, entry.workspace_id)
        self._audits[entry.workspace_id].append(entry)
        return entry

    def list_audit_logs(self, user_id: str, workspace_id: str) -> list[AuditEntry]:
        self._assert_owner(user_id, workspace_id)
        return list(self._audits[workspace_id])
