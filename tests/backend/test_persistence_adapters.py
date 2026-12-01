from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from backend.app.adapters.repository import CheckpointNotFoundError, TenantAccessError
from backend.app.adapters.sqlite_repository import SQLiteWorkspaceRepository
from backend.app.adapters.supabase_repository import (
    SupabaseConfig,
    SupabaseWorkspaceRepository,
)
from backend.app.domain.models import CapabilityGroup, CommandEnvelope, PermissionMode
from backend.app.services.command_bus import ApprovalStateError, CommandBus


def test_sqlite_repository_persists_across_restarts_and_enforces_tenant_isolation(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "thesis_companion.db"
    repo1 = SQLiteWorkspaceRepository(db_file)
    ws = repo1.create_workspace(
        owner_id="user_a",
        title="Skripsi Persisten",
        permission_mode=PermissionMode.APPROVE_EDITS,
    )
    bus1 = CommandBus(repo=repo1)

    pending = bus1.execute(
        "user_a",
        CommandEnvelope(
            command_id="c1",
            workspace_id=ws.id,
            actor="agent",
            session_id="s1",
            declared_mode=PermissionMode.APPROVE_EDITS,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/01_intro.tex", "content": "Hello SQLite"},
            rationale="create chapter",
        ),
    )
    assert pending.approval_id is not None
    done = bus1.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)
    assert done.decision == "executed"
    assert done.checkpoint_id is not None

    # Simulate process restart with fresh repository instance
    repo2 = SQLiteWorkspaceRepository(db_file)
    reloaded = repo2.get_workspace("user_a", ws.id)
    assert reloaded.title == "Skripsi Persisten"
    assert [f.path for f in reloaded.files.values()] == ["chapters/01_intro.tex"]
    assert len(repo2.list_audit_logs("user_a", ws.id)) >= 2
    assert len(repo2.list_checkpoints("user_a", ws.id)) == 1

    # Cross-tenant access blocked across all operations
    with pytest.raises(TenantAccessError):
        repo2.get_workspace("user_b", ws.id)
    with pytest.raises(TenantAccessError):
        repo2.restore_checkpoint("user_b", ws.id, done.checkpoint_id)
    with pytest.raises(TenantAccessError):
        repo2.list_audit_logs("user_b", ws.id)

    # Approval replay rejected after restart too
    bus2 = CommandBus(repo=repo2)
    with pytest.raises(ApprovalStateError):
        bus2.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)

    # Undo restores files while preserving active permission_mode
    cur = repo2.get_workspace("user_a", ws.id)
    repo2.save_workspace(
        "user_a",
        cur.model_copy(update={"permission_mode": PermissionMode.AUTO_PILOT}),
    )
    restored = bus2.undo_checkpoint("user_a", ws.id, done.checkpoint_id)
    assert restored.files == {}
    assert restored.permission_mode == PermissionMode.AUTO_PILOT

    # Missing checkpoint rejected cleanly
    with pytest.raises(CheckpointNotFoundError):
        repo2.restore_checkpoint("user_a", ws.id, "cp_missing")


def test_sqlite_repository_concurrent_approval_cas(tmp_path: Path) -> None:
    db_file = tmp_path / "race.db"
    repo = SQLiteWorkspaceRepository(db_file)
    ws = repo.create_workspace(
        owner_id="user_a",
        title="SQLite Race",
        permission_mode=PermissionMode.APPROVE_EDITS,
    )
    bus = CommandBus(repo=repo)
    pending = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c_race",
            workspace_id=ws.id,
            actor="agent",
            session_id="s1",
            declared_mode=PermissionMode.APPROVE_EDITS,
            declared_groups=[CapabilityGroup.UI_THEME_SETTINGS],
            command="theme.set",
            payload={"theme": "sepia-reading"},
            rationale="theme",
        ),
    )
    assert pending.approval_id is not None
    apr_id = pending.approval_id

    def _attempt(_: int) -> str:
        try:
            res = bus.resolve_approval("user_a", ws.id, apr_id, approve=True)
            return res.decision.value
        except ApprovalStateError:
            return "conflict"

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(_attempt, range(8)))

    assert outcomes.count("executed") == 1
    assert outcomes.count("conflict") == 7


def test_supabase_repository_sends_rls_headers_and_handles_zero_rows_as_403() -> None:
    stored: dict[str, dict[str, object]] = {}
    captured_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(dict(request.headers))
        path = request.url.path
        if request.method == "POST" and path.endswith("/rest/v1/workspaces"):
            payload = json.loads(request.content.decode("utf-8"))
            stored[payload["id"]] = payload
            return httpx.Response(201, json=[payload])
        if request.method == "GET" and path.endswith("/rest/v1/workspaces"):
            ws_id = request.url.params.get("id", "").removeprefix("eq.")
            owner_id = request.url.params.get("owner_id", "").removeprefix("eq.")
            row = stored.get(ws_id)
            if row and row["owner_id"] == owner_id:
                return httpx.Response(200, json=[row])
            return httpx.Response(200, json=[])
        return httpx.Response(404, json={"detail": "unhandled"})

    cfg = SupabaseConfig(
        url="https://demo.supabase.co",
        anon_key=SecretStr("sb_anon_demo_key"),
        access_token=SecretStr("user_jwt_secret_token"),
    )
    assert "user_jwt_secret_token" not in repr(cfg)
    assert "sb_anon_demo_key" not in repr(cfg)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    repo = SupabaseWorkspaceRepository(config=cfg, client=client)

    ws = repo.create_workspace(owner_id="user_a", title="Cloud Skripsi")
    fetched = repo.get_workspace("user_a", ws.id)
    assert fetched.title == "Cloud Skripsi"
    assert captured_headers[0]["apikey"] == "sb_anon_demo_key"
    assert captured_headers[0]["authorization"] == "Bearer user_jwt_secret_token"

    # RLS returns empty list for wrong owner -> must raise TenantAccessError (403)
    with pytest.raises(TenantAccessError):
        repo.get_workspace("intruder", ws.id)


def test_supabase_rls_migration_covers_all_core_tables() -> None:
    sql_path = Path("backend/migrations/001_supabase_rls.sql")
    assert sql_path.is_file()
    sql = sql_path.read_text(encoding="utf-8")
    for table in (
        "workspaces",
        "checkpoints",
        "pending_approvals",
        "permission_audit_logs",
    ):
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;" in sql
        assert f"ON {table}" in sql
    assert "auth.uid()" in sql
