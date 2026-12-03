from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from threading import RLock
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator

from backend.app.adapters.repository import (
    ApprovalStateError,
    CheckpointNotFoundError,
    TenantAccessError,
)
from backend.app.domain.models import (
    AuditEntry,
    CapabilityGroup,
    Checkpoint,
    CitationStyle,
    PendingApproval,
    PermissionMode,
    WorkspaceState,
)

_SAFE_FILTER_ID_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,128}$")


def _validate_filter_id(value: str, field_name: str) -> str:
    if not _SAFE_FILTER_ID_RE.match(value):
        raise ValueError(f"Invalid PostgREST filter identifier for {field_name!r}.")
    return value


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
    """Request-scoped Supabase PostgREST RLS adapter implementing WorkspaceRepository."""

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

    def _request_json(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        prefer: str | None = None,
    ) -> list[dict[str, Any]]:
        try:
            resp = self._client.request(
                method,
                self._rest_url(table),
                headers=self._headers(prefer=prefer),
                params=params,
                json=json_body,
            )
            if resp.status_code in {401, 403}:
                raise TenantAccessError("Workspace access denied by Supabase RLS policy.")
            resp.raise_for_status()
            data = resp.json()
        except TenantAccessError:
            raise
        except httpx.HTTPError:
            # Strip httpx.Request (which holds apikey & Authorization headers) from exception chain
            raise RuntimeError(
                f"Supabase PostgREST request failed for table {table!r}."
            ) from None
        except ValueError:
            raise RuntimeError(
                f"Supabase PostgREST returned invalid JSON for table {table!r}."
            ) from None

        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected PostgREST response shape for table {table!r}.")
        return data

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
        _validate_filter_id(owner_id, "owner_id")
        ws = WorkspaceState(
            id=f"ws_{uuid4().hex[:12]}",
            owner_id=owner_id,
            title=title,
            permission_mode=permission_mode,
            citation_style=citation_style,
        )
        rows = self._request_json(
            "POST",
            "workspaces",
            prefer="return=representation",
            json_body={
                "id": ws.id,
                "owner_id": ws.owner_id,
                "title": ws.title,
                "permission_mode": ws.permission_mode.value,
                "citation_style": ws.citation_style.value,
                "state_json": ws.model_dump(mode="json"),
            },
        )
        row = self._require_row(rows)
        return WorkspaceState.model_validate(row["state_json"])

    def get_workspace(self, user_id: str, workspace_id: str) -> WorkspaceState:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(workspace_id, "workspace_id")
        rows = self._request_json(
            "GET",
            "workspaces",
            params={"id": f"eq.{wid}", "owner_id": f"eq.{uid}", "select": "*"},
        )
        row = self._require_row(rows)
        return WorkspaceState.model_validate(row["state_json"])

    def list_workspaces(self, user_id: str) -> list[WorkspaceState]:
        uid = _validate_filter_id(user_id, "user_id")
        rows = self._request_json(
            "GET",
            "workspaces",
            params={"owner_id": f"eq.{uid}", "select": "*"},
        )
        return [WorkspaceState.model_validate(r["state_json"]) for r in rows]

    def save_workspace(self, user_id: str, state: WorkspaceState) -> WorkspaceState:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(state.id, "workspace_id")
        if state.owner_id != uid:
            raise TenantAccessError("Cannot save workspace owned by another tenant.")
        rows = self._request_json(
            "PATCH",
            "workspaces",
            prefer="return=representation",
            params={"id": f"eq.{wid}", "owner_id": f"eq.{uid}"},
            json_body={
                "title": state.title,
                "permission_mode": state.permission_mode.value,
                "citation_style": state.citation_style.value,
                "state_json": state.model_dump(mode="json"),
            },
        )
        row = self._require_row(rows)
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
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(workspace_id, "workspace_id")
        if snapshot.id != wid or snapshot.owner_id != uid:
            raise TenantAccessError("Checkpoint snapshot tenant/workspace mismatch.")
        cp = Checkpoint(
            id=f"cp_{uuid4().hex[:12]}",
            workspace_id=wid,
            command_id=command_id,
            capability_group=capability_group,
            snapshot=snapshot.model_copy(deep=True),
        )
        rows = self._request_json(
            "POST",
            "checkpoints",
            prefer="return=representation",
            json_body={
                "id": cp.id,
                "workspace_id": wid,
                "owner_id": uid,
                "command_id": command_id,
                "capability_group": capability_group.value if capability_group else None,
                "snapshot_json": cp.model_dump(mode="json"),
            },
        )
        row = self._require_row(rows)
        return Checkpoint.model_validate(row["snapshot_json"])

    def get_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> Checkpoint | None:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(workspace_id, "workspace_id")
        cid = _validate_filter_id(checkpoint_id, "checkpoint_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "GET",
            "checkpoints",
            params={
                "id": f"eq.{cid}",
                "workspace_id": f"eq.{wid}",
                "owner_id": f"eq.{uid}",
                "select": "*",
            },
        )
        if not rows:
            return None
        return Checkpoint.model_validate(rows[0]["snapshot_json"])

    def list_checkpoints(self, user_id: str, workspace_id: str) -> list[Checkpoint]:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(workspace_id, "workspace_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "GET",
            "checkpoints",
            params={
                "workspace_id": f"eq.{wid}",
                "owner_id": f"eq.{uid}",
                "select": "*",
                "order": "created_at.asc",
            },
        )
        return [Checkpoint.model_validate(r["snapshot_json"]) for r in rows]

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
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(approval.workspace_id, "workspace_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "POST",
            "pending_approvals",
            prefer="return=representation",
            json_body={
                "approval_id": approval.approval_id,
                "workspace_id": wid,
                "owner_id": uid,
                "status": approval.status,
                "approval_json": approval.model_dump(mode="json"),
            },
        )
        row = self._require_row(rows)
        return PendingApproval.model_validate(row["approval_json"])

    def get_pending_approval(
        self,
        user_id: str,
        workspace_id: str,
        approval_id: str,
    ) -> PendingApproval | None:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(workspace_id, "workspace_id")
        aid = _validate_filter_id(approval_id, "approval_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "GET",
            "pending_approvals",
            params={
                "approval_id": f"eq.{aid}",
                "workspace_id": f"eq.{wid}",
                "owner_id": f"eq.{uid}",
                "select": "*",
            },
        )
        if not rows:
            return None
        return PendingApproval.model_validate(rows[0]["approval_json"])

    def update_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(approval.workspace_id, "workspace_id")
        aid = _validate_filter_id(approval.approval_id, "approval_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "PATCH",
            "pending_approvals",
            prefer="return=representation",
            params={
                "approval_id": f"eq.{aid}",
                "workspace_id": f"eq.{wid}",
                "owner_id": f"eq.{uid}",
                "status": "eq.pending",
            },
            json_body={
                "status": approval.status,
                "approval_json": approval.model_dump(mode="json"),
            },
        )
        if not rows:
            raise ApprovalStateError(
                f"Approval {approval.approval_id!r} was already resolved or not found."
            )
        return PendingApproval.model_validate(rows[0]["approval_json"])

    def list_pending_approvals(
        self,
        user_id: str,
        workspace_id: str,
    ) -> list[PendingApproval]:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(workspace_id, "workspace_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "GET",
            "pending_approvals",
            params={
                "workspace_id": f"eq.{wid}",
                "owner_id": f"eq.{uid}",
                "select": "*",
                "order": "created_at.asc",
            },
        )
        return [PendingApproval.model_validate(r["approval_json"]) for r in rows]

    def append_audit(self, user_id: str, entry: AuditEntry) -> AuditEntry:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(entry.workspace_id, "workspace_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "POST",
            "permission_audit_logs",
            prefer="return=representation",
            json_body={
                "id": entry.id,
                "workspace_id": wid,
                "owner_id": uid,
                "command_id": entry.command_id,
                "decision": entry.decision.value,
                "audit_json": entry.model_dump(mode="json"),
            },
        )
        row = self._require_row(rows)
        return AuditEntry.model_validate(row["audit_json"])

    def list_audit_logs(self, user_id: str, workspace_id: str) -> list[AuditEntry]:
        uid = _validate_filter_id(user_id, "user_id")
        wid = _validate_filter_id(workspace_id, "workspace_id")
        self.get_workspace(uid, wid)
        rows = self._request_json(
            "GET",
            "permission_audit_logs",
            params={
                "workspace_id": f"eq.{wid}",
                "owner_id": f"eq.{uid}",
                "select": "*",
                "order": "created_at.asc",
            },
        )
        return [AuditEntry.model_validate(r["audit_json"]) for r in rows]
