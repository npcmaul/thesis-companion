from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from backend.app.adapters.mock_agent import DeterministicMockAgent
from backend.app.adapters.repository import (
    CheckpointNotFoundError,
    InMemoryWorkspaceRepository,
    TenantAccessError,
    WorkspaceRepository,
)
from backend.app.domain.models import (
    AgUiEvent,
    CitationStyle,
    CommandEnvelope,
    CommandResult,
    InvalidPathError,
    PermissionMode,
    ResourceNotFoundError,
    WorkspaceState,
)
from backend.app.services.auto_dafpus import DafpusBuildResult, build_strict_cited_dafpus
from backend.app.services.command_bus import (
    ApprovalStateError,
    CommandBus,
    ReadOnlyWorkspaceError,
)
from backend.app.services.event_hub import EventHub


class CreateWorkspaceRequest(BaseModel):
    title: str
    permission_mode: PermissionMode = PermissionMode.APPROVE_EDITS
    citation_style: CitationStyle = CitationStyle.APA7


class ResolveApprovalRequest(BaseModel):
    approve: bool


class MockRunRequest(BaseModel):
    scenario: str
    session_id: str = "mock_session"


class MockRunResponse(BaseModel):
    results: list[CommandResult]


def _require_user_id(
    x_user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
) -> str:
    if x_user_id is None or not x_user_id.strip():
        raise HTTPException(status_code=401, detail="Missing X-User-Id header.")
    return x_user_id.strip()


UserIdDep = Annotated[str, Depends(_require_user_id)]


def _ordered_tex_contents(ws: WorkspaceState) -> list[str]:
    """Collect manuscript .tex contents in Vertical Timeline order, then remaining .tex files."""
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


def create_app(repo: WorkspaceRepository | None = None) -> FastAPI:
    repository: WorkspaceRepository = repo or InMemoryWorkspaceRepository()
    event_hub = EventHub()
    bus = CommandBus(
        repo=repository,
        event_sink=lambda ev: event_hub.publish(ev.workspace_id, ev),
    )
    mock_agent = DeterministicMockAgent(bus=bus, event_hub=event_hub, repo=repository)

    app = FastAPI(title="Thesis Companion Deterministic Orchestrator", version="0.1.0")

    @app.exception_handler(TenantAccessError)
    async def _handle_tenant_error(_request: Request, exc: TenantAccessError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(ReadOnlyWorkspaceError)
    async def _handle_readonly_error(
        _request: Request,
        exc: ReadOnlyWorkspaceError,
    ) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(ApprovalStateError)
    async def _handle_approval_error(_request: Request, exc: ApprovalStateError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(InvalidPathError)
    async def _handle_path_error(_request: Request, exc: InvalidPathError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(CheckpointNotFoundError)
    async def _handle_cp_error(_request: Request, exc: CheckpointNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ResourceNotFoundError)
    async def _handle_resource_error(
        _request: Request,
        exc: ResourceNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def _handle_value_error(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.post("/api/v1/workspaces", response_model=WorkspaceState)
    def create_workspace(
        body: CreateWorkspaceRequest,
        user_id: UserIdDep,
    ) -> WorkspaceState:
        return repository.create_workspace(
            owner_id=user_id,
            title=body.title,
            permission_mode=body.permission_mode,
            citation_style=body.citation_style,
        )

    @app.get("/api/v1/workspaces/{workspace_id}", response_model=WorkspaceState)
    def get_workspace(
        workspace_id: str,
        user_id: UserIdDep,
    ) -> WorkspaceState:
        return repository.get_workspace(user_id, workspace_id)

    @app.post("/api/v1/workspaces/{workspace_id}/commands", response_model=CommandResult)
    def execute_command(
        workspace_id: str,
        envelope: CommandEnvelope,
        user_id: UserIdDep,
    ) -> CommandResult:
        if envelope.workspace_id != workspace_id:
            raise ValueError("CommandEnvelope.workspace_id must match URL workspace_id.")
        return bus.execute(user_id=user_id, envelope=envelope)

    @app.post(
        "/api/v1/workspaces/{workspace_id}/approvals/{approval_id}",
        response_model=CommandResult,
    )
    def resolve_approval(
        workspace_id: str,
        approval_id: str,
        body: ResolveApprovalRequest,
        user_id: UserIdDep,
    ) -> CommandResult:
        return bus.resolve_approval(
            user_id=user_id,
            workspace_id=workspace_id,
            approval_id=approval_id,
            approve=body.approve,
        )

    @app.post(
        "/api/v1/workspaces/{workspace_id}/checkpoints/{checkpoint_id}/undo",
        response_model=WorkspaceState,
    )
    def undo_checkpoint(
        workspace_id: str,
        checkpoint_id: str,
        user_id: UserIdDep,
    ) -> WorkspaceState:
        return bus.undo_checkpoint(
            user_id=user_id,
            workspace_id=workspace_id,
            checkpoint_id=checkpoint_id,
        )

    @app.get("/api/v1/workspaces/{workspace_id}/dafpus", response_model=DafpusBuildResult)
    def get_dafpus(
        workspace_id: str,
        user_id: UserIdDep,
        style: Annotated[CitationStyle | None, Query()] = None,
    ) -> DafpusBuildResult:
        ws = repository.get_workspace(user_id, workspace_id)
        tex_contents = _ordered_tex_contents(ws)
        effective_style = style or ws.citation_style
        return build_strict_cited_dafpus(ws.library, tex_contents, style=effective_style)

    @app.post("/api/v1/workspaces/{workspace_id}/agent/mock-run", response_model=MockRunResponse)
    def run_mock_agent(
        workspace_id: str,
        body: MockRunRequest,
        user_id: UserIdDep,
    ) -> MockRunResponse:
        results = mock_agent.run_scenario(
            user_id=user_id,
            workspace_id=workspace_id,
            scenario=body.scenario,
            session_id=body.session_id,
        )
        return MockRunResponse(results=results)

    @app.get("/api/v1/workspaces/{workspace_id}/events")
    async def stream_events(
        workspace_id: str,
        user_id: UserIdDep,
        replay_only: Annotated[bool, Query()] = False,
    ) -> StreamingResponse:
        ws = repository.get_workspace(user_id, workspace_id)
        snapshot_event = AgUiEvent(
            event_id=f"ev_{uuid4().hex[:12]}",
            workspace_id=workspace_id,
            event_type="STATE_SNAPSHOT",
            payload={"workspace": ws.model_dump(mode="json")},
        )

        async def _generator() -> AsyncIterator[str]:
            yield event_hub.format_sse(snapshot_event)
            async for ev in event_hub.stream_from_snapshot(
                workspace_id,
                replay_only=replay_only,
            ):
                yield event_hub.format_sse(ev)

        return StreamingResponse(_generator(), media_type="text/event-stream")

    return app
