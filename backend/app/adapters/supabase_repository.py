from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from threading import RLock
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator

from backend.app.adapters.repository import CheckpointNotFoundError, TenantAccessError
from backend.app.domain.models import (
    AuditEntry,
    CapabilityGroup,
    Checkpoint,
    CitationStyle,
    PendingApproval,
    PermissionMode,
    WorkspaceState,
)


class SupabaseConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    url: str
    anon_key: SecretStr
    access_token: SecretStr
    timeout_seconds: float = 10.0

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        parsed = urlparse(cleaned)
        if parsed.scheme == "https" and parsed.netloc:
            return cleaned
        if parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}:
            return cleaned
        raise ValueError("Supabase URL must use https:// (or http://localhost for local dev).")


class SupabaseWorkspaceRepository:
    """Supabase PostgREST RLS adapter implementing WorkspaceRepository over httpx."""

    def __init__(
        self,
        *,
        config: SupabaseConfig,
        client: httpx.Client | None = None,
    ) -> None:
        self._config = config
        self._lock = RLock()
        self._client = client or httpx.Client(timeout=config.timeout_seconds)

    def _headers(self, *, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self._config.anon_key.get_secret_value(),
            "Authorization": f"Bearer {self._config.access_token.get_secret_value()}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _rest_url(self, table: str) -> str:
        return f"{self._config.url}/rest/v1/{table}"

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            yield

    def _require_row(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if not rows:
            raise TenantAccessError("Workspace access denied by RLS policy.")
        return rows[0]

    def create_workspace(
        self,
        owner_id: str,
        title: str,
        *,
        permission_mode: PermissionMode = PermissionMode.APPROVE_EDITS,
        citation_style: CitationStyle = CitationStyle.APA7,
    ) -> WorkspaceState:
        ws = WorkspaceState(
            id=f"ws_{uuid4().hex[:12]}",
            owner_id=owner_id,
            title=title,
            permission_mode=permission_mode,
            citation_style=citation_style,
        )
        payload = {
            "id": ws.id,
            "owner_id": ws.owner_id,
            "title": ws.title,
            "permission_mode": ws.permission_mode.value,
            "citation_style": ws.citation_style.value,
            "state_json": ws.model_dump(mode="json"),
        }
        resp = self._client.post(
            self._rest_url("workspaces"),
            headers=self._headers(prefer="return=representation"),
            json=payload,
        )
        resp.raise_for_status()
        row = self._require_row(resp.json())
        return WorkspaceState.model_validate(row["state_json"])

    def get_workspace(self, user_id: str, workspace_id: str) -> WorkspaceState:
        resp = self._client.get(
            self._rest_url("workspaces"),
            headers=self._headers(),
            params={"id": f"eq.{workspace_id}", "owner_id": f"eq.{user_id}", "select": "*"},
        )
        resp.raise_for_status()
        row = self._require_row(resp.json())
        return WorkspaceState.model_validate(row["state_json"])

    def list_workspaces(self, user_id: str) -> list[WorkspaceState]:
        resp = self._client.get(
            self._rest_url("workspaces"),
            headers=self._headers(),
            params={"owner_id": f"eq.{user_id}", "select": "*"},
        )
        resp.raise_for_status()
        return [WorkspaceState.model_validate(r["state_json"]) for r in resp.json()]

    def save_workspace(self, user_id: str, state: WorkspaceState) -> WorkspaceState:
        if state.owner_id != user_id:
            raise TenantAccessError("Cannot save workspace owned by another tenant.")
        resp = self._client.patch(
            self._rest_url("workspaces"),
            headers=self._headers(prefer="return=representation"),
            params={"id": f"eq.{state.id}", "owner_id": f"eq.{user_id}"},
            json={
                "title": state.title,
                "permission_mode": state.permission_mode.value,
                "citation_style": state.citation_style.value,
                "state_json": state.model_dump(mode="json"),
            },
        )
        resp.raise_for_status()
        row = self._require_row(resp.json())
        return WorkspaceState.model_validate(row["state_json"])

    def create_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        command_id: str,
        snapshot: WorkspaceState,
        *,
        capability_group: CapabilityGroup | None = None,
    ) -> Checkpoint:
        if snapshot.id != workspace_id or snapshot.owner_id != user_id:
            raise TenantAccessError("Checkpoint snapshot tenant/workspace mismatch.")
        cp = Checkpoint(
            id=f"cp_{uuid4().hex[:12]}",
            workspace_id=workspace_id,
            command_id=command_id,
            capability_group=capability_group,
            snapshot=snapshot.model_copy(deep=True),
        )
        resp = self._client.post(
            self._rest_url("checkpoints"),
            headers=self._headers(prefer="return=representation"),
            json={
                "id": cp.id,
                "workspace_id": workspace_id,
                "owner_id": user_id,
                "command_id": command_id,
                "capability_group": capability_group.value if capability_group else None,
                "snapshot_json": cp.model_dump(mode="json"),
            },
        )
        resp.raise_for_status()
        row = self._require_row(resp.json())
        return Checkpoint.model_validate(row["snapshot_json"])

    def get_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> Checkpoint | None:
        self.get_workspace(user_id, workspace_id)
        resp = self._client.get(
            self._rest_url("checkpoints"),
            headers=self._headers(),
            params={
                "id": f"eq.{checkpoint_id}",
                "workspace_id": f"eq.{workspace_id}",
                "owner_id": f"eq.{user_id}",
                "select": "*",
            },
        )
        resp.raise_for_status()
        rows = resp.json()
        if not rows:
            return None
        return Checkpoint.model_validate(rows[0]["snapshot_json"])

    def list_checkpoints(self, user_id: str, workspace_id: str) -> list[Checkpoint]:
        self.get_workspace(user_id, workspace_id)
        resp = self._client.get(
            self._rest_url("checkpoints"),
            headers=self._headers(),
            params={
                "workspace_id": f"eq.{workspace_id}",
                "owner_id": f"eq.{user_id}",
                "select": "*",
            },
        )
        resp.raise_for_status()
        return [Checkpoint.model_validate(r["snapshot_json"]) for r in resp.json()]

    def restore_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> WorkspaceState:
        current = self.get_workspace(user_id, workspace_id)
        cp = self.get_checkpoint(user_id, workspace_id, checkpoint_id)
        if cp is None or cp.workspace_id != workspace_id:
            raise CheckpointNotFoundError(
                f"Checkpoint {checkpoint_id!r} not found in workspace {workspace_id!r}."
            )
        restored = cp.snapshot.model_copy(
            deep=True,
            update={
                "owner_id": current.owner_id,
                "permission_mode": current.permission_mode,
            },
        )
        return self.save_workspace(user_id, restored)

    def save_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval:
        self.get_workspace(user_id, approval.workspace_id)
        resp = self._client.post(
            self._rest_url("pending_approvals"),
            headers=self._headers(prefer="return=representation"),
            json={
                "approval_id": approval.approval_id,
                "workspace_id": approval.workspace_id,
                "owner_id": user_id,
                "status": approval.status,
                "approval_json": approval.model_dump(mode="json"),
            },
        )
        resp.raise_for_status()
        row = self._require_row(resp.json())
        return PendingApproval.model_validate(row["approval_json"])

    def get_pending_approval(
        self,
        user_id: str,
        workspace_id: str,
        approval_id: str,
    ) -> PendingApproval | None:
        self.get_workspace(user_id, workspace_id)
        resp = self._client.get(
            self._rest_url("pending_approvals"),
            headers=self._headers(),
            params={
                "approval_id": f"eq.{approval_id}",
                "workspace_id": f"eq.{workspace_id}",
                "owner_id": f"eq.{user_id}",
                "select": "*",
            },
        )
        resp.raise_for_status()
        rows = resp.json()
        if not rows:
            return None
        return PendingApproval.model_validate(rows[0]["approval_json"])

    def update_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval:
        self.get_workspace(user_id, approval.workspace_id)
        resp = self._client.patch(
            self._rest_url("pending_approvals"),
            headers=self._headers(prefer="return=representation"),
            params={
                "approval_id": f"eq.{approval.approval_id}",
                "workspace_id": f"eq.{approval.workspace_id}",
                "owner_id": f"eq.{user_id}",
            },
            json={
                "status": approval.status,
                "approval_json": approval.model_dump(mode="json"),
            },
        )
        resp.raise_for_status()
        row = self._require_row(resp.json())
        return PendingApproval.model_validate(row["approval_json"])

    def list_pending_approvals(
        self,
        user_id: str,
        workspace_id: str,
    ) -> list[PendingApproval]:
        self.get_workspace(user_id, workspace_id)
        resp = self._client.get(
            self._rest_url("pending_approvals"),
            headers=self._headers(),
            params={
                "workspace_id": f"eq.{workspace_id}",
                "owner_id": f"eq.{user_id}",
                "select": "*",
            },
        )
        resp.raise_for_status()
        return [PendingApproval.model_validate(r["approval_json"]) for r in resp.json()]

    def append_audit(self, user_id: str, entry: AuditEntry) -> AuditEntry:
        self.get_workspace(user_id, entry.workspace_id)
        resp = self._client.post(
            self._rest_url("permission_audit_logs"),
            headers=self._headers(prefer="return=representation"),
            json={
                "id": entry.id,
                "workspace_id": entry.workspace_id,
                "owner_id": user_id,
                "command_id": entry.command_id,
                "decision": entry.decision.value,
                "audit_json": entry.model_dump(mode="json"),
            },
        )
        resp.raise_for_status()
        row = self._require_row(resp.json())
        return AuditEntry.model_validate(row["audit_json"])

    def list_audit_logs(self, user_id: str, workspace_id: str) -> list[AuditEntry]:
        self.get_workspace(user_id, workspace_id)
        resp = self._client.get(
            self._rest_url("permission_audit_logs"),
            headers=self._headers(),
            params={
                "workspace_id": f"eq.{workspace_id}",
                "owner_id": f"eq.{user_id}",
                "select": "*",
            },
        )
        resp.raise_for_status()
        return [AuditEntry.model_validate(r["audit_json"]) for r in resp.json()]
