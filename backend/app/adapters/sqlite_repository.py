from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from uuid import uuid4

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

_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    state_json TEXT NOT NULL,
    UNIQUE (id, owner_id)
);

CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    checkpoint_json TEXT NOT NULL,
    FOREIGN KEY (workspace_id, owner_id) REFERENCES workspaces(id, owner_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pending_approvals (
    approval_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    status TEXT NOT NULL,
    approval_json TEXT NOT NULL,
    FOREIGN KEY (workspace_id, owner_id) REFERENCES workspaces(id, owner_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS permission_audit_logs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    workspace_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    audit_json TEXT NOT NULL,
    FOREIGN KEY (workspace_id, owner_id) REFERENCES workspaces(id, owner_id) ON DELETE CASCADE
);
"""


class SQLiteWorkspaceRepository:
    """Thread-safe ACID SQLite implementation of WorkspaceRepository with strict tenant scoping."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        self._lock = RLock()
        self._tx_depth = 0
        # Explicit transaction control (isolation_level=None) for BEGIN IMMEDIATE + SAVEPOINT
        self._conn = sqlite3.connect(
            self._db_path,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.execute("PRAGMA busy_timeout = 5000;")
        self._conn.executescript(_SCHEMA_SQL)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            self._tx_depth += 1
            depth = self._tx_depth
            is_outer = depth == 1
            sp_name = f"sp_{depth}"
            if is_outer:
                self._conn.execute("BEGIN IMMEDIATE")
            else:
                self._conn.execute(f"SAVEPOINT {sp_name}")
            try:
                yield
                if is_outer:
                    self._conn.execute("COMMIT")
                else:
                    self._conn.execute(f"RELEASE SAVEPOINT {sp_name}")
            except BaseException:
                if is_outer:
                    self._conn.execute("ROLLBACK")
                else:
                    self._conn.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
                    self._conn.execute(f"RELEASE SAVEPOINT {sp_name}")
                raise
            finally:
                self._tx_depth -= 1

    def _assert_owner(self, user_id: str, workspace_id: str) -> WorkspaceState:
        row = self._conn.execute(
            "SELECT owner_id, state_json FROM workspaces WHERE id = ?",
            (workspace_id,),
        ).fetchone()
        if row is None or row[0] != user_id:
            raise TenantAccessError("Workspace access denied for tenant.")
        return WorkspaceState.model_validate_json(row[1])

    def create_workspace(
        self,
        owner_id: str,
        title: str,
        *,
        permission_mode: PermissionMode = PermissionMode.APPROVE_EDITS,
        citation_style: CitationStyle = CitationStyle.APA7,
    ) -> WorkspaceState:
        with self.transaction():
            ws_id = f"ws_{uuid4().hex[:12]}"
            ws = WorkspaceState(
                id=ws_id,
                owner_id=owner_id,
                title=title,
                permission_mode=permission_mode,
                citation_style=citation_style,
            )
            self._conn.execute(
                "INSERT INTO workspaces (id, owner_id, state_json) VALUES (?, ?, ?)",
                (ws.id, ws.owner_id, ws.model_dump_json()),
            )
            return ws

    def get_workspace(self, user_id: str, workspace_id: str) -> WorkspaceState:
        with self._lock:
            return self._assert_owner(user_id, workspace_id)

    def list_workspaces(self, user_id: str) -> list[WorkspaceState]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT state_json FROM workspaces WHERE owner_id = ? ORDER BY id",
                (user_id,),
            ).fetchall()
            return [WorkspaceState.model_validate_json(r[0]) for r in rows]

    def save_workspace(self, user_id: str, state: WorkspaceState) -> WorkspaceState:
        with self.transaction():
            current = self._assert_owner(user_id, state.id)
            if state.owner_id != current.owner_id:
                raise TenantAccessError("Cannot reassign workspace ownership.")
            self._conn.execute(
                "UPDATE workspaces SET state_json = ? WHERE id = ? AND owner_id = ?",
                (state.model_dump_json(), state.id, user_id),
            )
            return state

    def create_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        command_id: str,
        snapshot: WorkspaceState,
        *,
        capability_group: CapabilityGroup | None = None,
    ) -> Checkpoint:
        with self.transaction():
            self._assert_owner(user_id, workspace_id)
            if snapshot.id != workspace_id or snapshot.owner_id != user_id:
                raise TenantAccessError("Checkpoint snapshot tenant/workspace mismatch.")
            cp = Checkpoint(
                id=f"cp_{uuid4().hex[:12]}",
                workspace_id=workspace_id,
                command_id=command_id,
                capability_group=capability_group,
                snapshot=snapshot.model_copy(deep=True),
            )
            self._conn.execute(
                (
                    "INSERT INTO checkpoints (id, workspace_id, owner_id, checkpoint_json) "
                    "VALUES (?, ?, ?, ?)"
                ),
                (cp.id, workspace_id, user_id, cp.model_dump_json()),
            )
            return cp

    def get_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> Checkpoint | None:
        with self._lock:
            self._assert_owner(user_id, workspace_id)
            row = self._conn.execute(
                (
                    "SELECT checkpoint_json FROM checkpoints "
                    "WHERE id = ? AND workspace_id = ? AND owner_id = ?"
                ),
                (checkpoint_id, workspace_id, user_id),
            ).fetchone()
            if row is None:
                return None
            return Checkpoint.model_validate_json(row[0])

    def list_checkpoints(self, user_id: str, workspace_id: str) -> list[Checkpoint]:
        with self._lock:
            self._assert_owner(user_id, workspace_id)
            rows = self._conn.execute(
                (
                    "SELECT checkpoint_json FROM checkpoints "
                    "WHERE workspace_id = ? AND owner_id = ? ORDER BY rowid"
                ),
                (workspace_id, user_id),
            ).fetchall()
            return [Checkpoint.model_validate_json(r[0]) for r in rows]

    def restore_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> WorkspaceState:
        with self.transaction():
            current = self._assert_owner(user_id, workspace_id)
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
            self._conn.execute(
                "UPDATE workspaces SET state_json = ? WHERE id = ? AND owner_id = ?",
                (restored.model_dump_json(), workspace_id, user_id),
            )
            return restored

    def save_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval:
        with self.transaction():
            self._assert_owner(user_id, approval.workspace_id)
            self._conn.execute(
                (
                    "INSERT INTO pending_approvals "
                    "(approval_id, workspace_id, owner_id, status, approval_json) "
                    "VALUES (?, ?, ?, ?, ?)"
                ),
                (
                    approval.approval_id,
                    approval.workspace_id,
                    user_id,
                    approval.status,
                    approval.model_dump_json(),
                ),
            )
            return approval

    def get_pending_approval(
        self,
        user_id: str,
        workspace_id: str,
        approval_id: str,
    ) -> PendingApproval | None:
        with self._lock:
            self._assert_owner(user_id, workspace_id)
            row = self._conn.execute(
                (
                    "SELECT approval_json FROM pending_approvals "
                    "WHERE approval_id = ? AND workspace_id = ? AND owner_id = ?"
                ),
                (approval_id, workspace_id, user_id),
            ).fetchone()
            if row is None:
                return None
            return PendingApproval.model_validate_json(row[0])

    def update_pending_approval(
        self,
        user_id: str,
        approval: PendingApproval,
    ) -> PendingApproval:
        with self.transaction():
            self._assert_owner(user_id, approval.workspace_id)
            cursor = self._conn.execute(
                (
                    "UPDATE pending_approvals SET status = ?, approval_json = ? "
                    "WHERE approval_id = ? AND workspace_id = ? AND owner_id = ? "
                    "AND status = 'pending'"
                ),
                (
                    approval.status,
                    approval.model_dump_json(),
                    approval.approval_id,
                    approval.workspace_id,
                    user_id,
                ),
            )
            if cursor.rowcount != 1:
                raise ApprovalStateError(
                    f"Approval {approval.approval_id!r} was already resolved or not found."
                )
            return approval

    def list_pending_approvals(
        self,
        user_id: str,
        workspace_id: str,
    ) -> list[PendingApproval]:
        with self._lock:
            self._assert_owner(user_id, workspace_id)
            rows = self._conn.execute(
                (
                    "SELECT approval_json FROM pending_approvals "
                    "WHERE workspace_id = ? AND owner_id = ? ORDER BY rowid"
                ),
                (workspace_id, user_id),
            ).fetchall()
            return [PendingApproval.model_validate_json(r[0]) for r in rows]

    def append_audit(self, user_id: str, entry: AuditEntry) -> AuditEntry:
        with self.transaction():
            self._assert_owner(user_id, entry.workspace_id)
            self._conn.execute(
                (
                    "INSERT INTO permission_audit_logs "
                    "(id, workspace_id, owner_id, audit_json) VALUES (?, ?, ?, ?)"
                ),
                (entry.id, entry.workspace_id, user_id, entry.model_dump_json()),
            )
            return entry

    def list_audit_logs(self, user_id: str, workspace_id: str) -> list[AuditEntry]:
        with self._lock:
            self._assert_owner(user_id, workspace_id)
            rows = self._conn.execute(
                (
                    "SELECT audit_json FROM permission_audit_logs "
                    "WHERE workspace_id = ? AND owner_id = ? ORDER BY seq"
                ),
                (workspace_id, user_id),
            ).fetchall()
            return [AuditEntry.model_validate_json(r[0]) for r in rows]
