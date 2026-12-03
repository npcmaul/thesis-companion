from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import uuid4

import anyio
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from backend.app.adapters.compiler import (
    CompilerAdapter,
    CompileRequest,
    CompileResult,
    DockerSandboxedCompilerAdapter,
)
from backend.app.adapters.literature import (
    InvalidPdfError,
    OpenAlexAdapter,
    ParsedPdfResult,
    PdfIngestionAdapter,
    UpstreamLiteratureError,
    ZoteroV3Adapter,
)
from backend.app.adapters.mock_agent import DeterministicMockAgent
from backend.app.adapters.repository import (
    CheckpointNotFoundError,
    InMemoryWorkspaceRepository,
    TenantAccessError,
    WorkspaceRepository,
)
from backend.app.domain.models import (
    AgUiEvent,
    AuditEntry,
    CapabilityGroup,
    Checkpoint,
    CitationStyle,
    CommandEnvelope,
    CommandResult,
    InvalidPathError,
    LibraryItem,
    PendingApproval,
    PermissionMode,
    ResourceNotFoundError,
    WorkspaceState,
)
from backend.app.services.auto_dafpus import DafpusBuildResult, build_strict_cited_dafpus
from backend.app.services.command_bus import (
    ApprovalStateError,
    CommandBus,
    ReadOnlyWorkspaceError,
    compute_json_patch,
)
from backend.app.services.event_hub import EventHub
from backend.app.services.zip_export import (
    build_manuscript_zip_bundle,
    ordered_manuscript_tex_contents,
)

_SAFE_USER_ID_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,128}$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9_.-]")


class CreateWorkspaceRequest(BaseModel):
    title: str
    permission_mode: PermissionMode = PermissionMode.APPROVE_EDITS
    citation_style: CitationStyle = CitationStyle.APA7


class UpdatePermissionModeRequest(BaseModel):
    permission_mode: PermissionMode


class ResolveApprovalRequest(BaseModel):
    approve: bool


class MockRunRequest(BaseModel):
    scenario: str
    session_id: str = "mock_session"


class MockRunResponse(BaseModel):
    results: list[CommandResult]


class OpenAlexImportRequest(BaseModel):
    query: str
    per_page: int = Field(default=10, ge=1, le=50)
    session_id: str = "literature_import"


class ZoteroImportRequest(BaseModel):
    zotero_user_id: str
    limit: int = Field(default=25, ge=1, le=100)
    session_id: str = "literature_import"


class LibraryImportResponse(BaseModel):
    imported_items: list[LibraryItem]
    command_result: CommandResult


class PdfUploadResponse(BaseModel):
    parsed: ParsedPdfResult | None = None
    command_result: CommandResult


class CompileEndpointResponse(BaseModel):
    command_result: CommandResult
    compile_result: CompileResult | None = None


def _require_user_id(
    x_user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
) -> str:
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Missing X-User-Id header.")
    cleaned = x_user_id.strip()
    if not _SAFE_USER_ID_RE.match(cleaned):
        raise HTTPException(status_code=401, detail="Invalid X-User-Id header.")
    return cleaned


UserIdDep = Annotated[str, Depends(_require_user_id)]


async def _read_upload_bounded(file: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise InvalidPdfError(f"PDF upload exceeds maximum allowed size ({max_bytes} bytes).")
        chunks.append(chunk)
    return b"".join(chunks)


def create_app(
    repo: WorkspaceRepository | None = None,
    *,
    openalex: OpenAlexAdapter | None = None,
    zotero: ZoteroV3Adapter | None = None,
    pdf_ingestion: PdfIngestionAdapter | None = None,
    compiler: CompilerAdapter | None = None,
    cors_origins: list[str] | None = None,
) -> FastAPI:
    repository: WorkspaceRepository = repo or InMemoryWorkspaceRepository()
    openalex_adapter = openalex or OpenAlexAdapter()
    zotero_adapter = zotero or ZoteroV3Adapter()
    pdf_adapter = pdf_ingestion or PdfIngestionAdapter()
    compiler_adapter: CompilerAdapter = compiler or DockerSandboxedCompilerAdapter()

    event_hub = EventHub()
    bus = CommandBus(
        repo=repository,
        event_sink=lambda ev: event_hub.publish(ev.workspace_id, ev),
        compiler=compiler_adapter,
    )
    mock_agent = DeterministicMockAgent(bus=bus, event_hub=event_hub, repo=repository)

    app = FastAPI(title="Thesis Companion Deterministic Orchestrator", version="0.3.0")
    allowed_origins = (
        cors_origins
        if cors_origins is not None
        else ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "X-User-Id", "X-Zotero-API-Key"],
        expose_headers=["Content-Disposition"],
    )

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

    @app.exception_handler(InvalidPdfError)
    async def _handle_pdf_error(_request: Request, exc: InvalidPdfError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(UpstreamLiteratureError)
    async def _handle_upstream_error(
        _request: Request,
        exc: UpstreamLiteratureError,
    ) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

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

    @app.get("/api/v1/workspaces", response_model=list[WorkspaceState])
    def list_workspaces(user_id: UserIdDep) -> list[WorkspaceState]:
        return repository.list_workspaces(user_id)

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

    @app.patch("/api/v1/workspaces/{workspace_id}/permission-mode", response_model=WorkspaceState)
    def update_permission_mode(
        workspace_id: str,
        body: UpdatePermissionModeRequest,
        user_id: UserIdDep,
    ) -> WorkspaceState:
        with repository.transaction():
            ws = repository.get_workspace(user_id, workspace_id)
            updated = ws.model_copy(update={"permission_mode": body.permission_mode})
            saved = repository.save_workspace(user_id, updated)
        patch = compute_json_patch(ws.model_dump(mode="json"), saved.model_dump(mode="json"))
        if patch:
            event_hub.publish(
                workspace_id,
                AgUiEvent(
                    event_id=f"ev_{uuid4().hex[:12]}",
                    workspace_id=workspace_id,
                    event_type="STATE_DELTA",
                    payload={"command_id": "permission_mode.set", "patch": patch},
                ),
            )
        return saved

    @app.get(
        "/api/v1/workspaces/{workspace_id}/approvals",
        response_model=list[PendingApproval],
    )
    def list_approvals(
        workspace_id: str,
        user_id: UserIdDep,
    ) -> list[PendingApproval]:
        return repository.list_pending_approvals(user_id, workspace_id)

    @app.get(
        "/api/v1/workspaces/{workspace_id}/checkpoints",
        response_model=list[Checkpoint],
    )
    def list_checkpoints(
        workspace_id: str,
        user_id: UserIdDep,
    ) -> list[Checkpoint]:
        return repository.list_checkpoints(user_id, workspace_id)

    @app.get(
        "/api/v1/workspaces/{workspace_id}/audit",
        response_model=list[AuditEntry],
    )
    def list_audit_logs(
        workspace_id: str,
        user_id: UserIdDep,
    ) -> list[AuditEntry]:
        return repository.list_audit_logs(user_id, workspace_id)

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
        tex_contents = ordered_manuscript_tex_contents(ws)
        effective_style = style or ws.citation_style
        return build_strict_cited_dafpus(ws.library, tex_contents, style=effective_style)

    @app.post(
        "/api/v1/workspaces/{workspace_id}/library/import/openalex",
        response_model=LibraryImportResponse,
    )
    def import_from_openalex(
        workspace_id: str,
        body: OpenAlexImportRequest,
        user_id: UserIdDep,
    ) -> LibraryImportResponse:
        ws = repository.get_workspace(user_id, workspace_id)
        if ws.permission_mode == PermissionMode.READ_ONLY:
            cmd_res = bus.execute(
                user_id=user_id,
                envelope=CommandEnvelope(
                    command_id=f"oa_{uuid4().hex[:10]}",
                    workspace_id=workspace_id,
                    actor="human",
                    session_id=body.session_id,
                    declared_mode=ws.permission_mode,
                    declared_groups=[CapabilityGroup.FILES_WRITE],
                    command="library.add",
                    payload={"items": []},
                    rationale=f"Import OpenAlex works for query: {body.query}",
                ),
            )
            return LibraryImportResponse(imported_items=[], command_result=cmd_res)

        items = openalex_adapter.search_works(body.query, per_page=body.per_page)
        cmd_res = bus.execute(
            user_id=user_id,
            envelope=CommandEnvelope(
                command_id=f"oa_{uuid4().hex[:10]}",
                workspace_id=workspace_id,
                actor="human",
                session_id=body.session_id,
                declared_mode=ws.permission_mode,
                declared_groups=[CapabilityGroup.FILES_WRITE],
                command="library.add",
                payload={"items": [item.model_dump(mode="json") for item in items]},
                rationale=f"Import {len(items)} OpenAlex works for query: {body.query}",
            ),
        )
        return LibraryImportResponse(imported_items=items, command_result=cmd_res)

    @app.post(
        "/api/v1/workspaces/{workspace_id}/library/import/zotero",
        response_model=LibraryImportResponse,
    )
    def import_from_zotero(
        workspace_id: str,
        body: ZoteroImportRequest,
        user_id: UserIdDep,
        x_zotero_api_key: Annotated[str | None, Header(alias="X-Zotero-API-Key")] = None,
    ) -> LibraryImportResponse:
        ws = repository.get_workspace(user_id, workspace_id)
        if x_zotero_api_key is None or not x_zotero_api_key.strip():
            raise ValueError("Missing X-Zotero-API-Key header.")

        if ws.permission_mode == PermissionMode.READ_ONLY:
            cmd_res = bus.execute(
                user_id=user_id,
                envelope=CommandEnvelope(
                    command_id=f"zot_{uuid4().hex[:10]}",
                    workspace_id=workspace_id,
                    actor="human",
                    session_id=body.session_id,
                    declared_mode=ws.permission_mode,
                    declared_groups=[CapabilityGroup.FILES_WRITE],
                    command="library.add",
                    payload={"items": []},
                    rationale=f"Import Zotero v3 library for user {body.zotero_user_id}",
                ),
            )
            return LibraryImportResponse(imported_items=[], command_result=cmd_res)

        items = zotero_adapter.fetch_user_items(
            zotero_user_id=body.zotero_user_id,
            api_key=x_zotero_api_key,
            limit=body.limit,
        )
        cmd_res = bus.execute(
            user_id=user_id,
            envelope=CommandEnvelope(
                command_id=f"zot_{uuid4().hex[:10]}",
                workspace_id=workspace_id,
                actor="human",
                session_id=body.session_id,
                declared_mode=ws.permission_mode,
                declared_groups=[CapabilityGroup.FILES_WRITE],
                command="library.add",
                payload={"items": [item.model_dump(mode="json") for item in items]},
                rationale=f"Import {len(items)} Zotero v3 works",
            ),
        )
        return LibraryImportResponse(imported_items=items, command_result=cmd_res)

    @app.post(
        "/api/v1/workspaces/{workspace_id}/library/upload-pdf",
        response_model=PdfUploadResponse,
    )
    async def upload_pdf(
        workspace_id: str,
        user_id: UserIdDep,
        file: Annotated[UploadFile, File(...)],
    ) -> PdfUploadResponse:
        ws = repository.get_workspace(user_id, workspace_id)
        if ws.permission_mode == PermissionMode.READ_ONLY:
            cmd_res = bus.execute(
                user_id=user_id,
                envelope=CommandEnvelope(
                    command_id=f"pdf_{uuid4().hex[:10]}",
                    workspace_id=workspace_id,
                    actor="human",
                    session_id="pdf_upload",
                    declared_mode=ws.permission_mode,
                    declared_groups=[CapabilityGroup.FILES_WRITE],
                    command="library.add",
                    payload={"items": []},
                    rationale="Upload local PDF rejected in read_only workspace",
                ),
            )
            return PdfUploadResponse(parsed=None, command_result=cmd_res)

        filename = file.filename or "upload.pdf"
        raw_bytes = await _read_upload_bounded(file, pdf_adapter.max_bytes)
        parsed = await anyio.to_thread.run_sync(
            lambda: pdf_adapter.ingest_pdf(filename=filename, raw_bytes=raw_bytes)
        )
        cmd_res = bus.execute(
            user_id=user_id,
            envelope=CommandEnvelope(
                command_id=f"pdf_{uuid4().hex[:10]}",
                workspace_id=workspace_id,
                actor="human",
                session_id="pdf_upload",
                declared_mode=ws.permission_mode,
                declared_groups=[CapabilityGroup.FILES_WRITE],
                command="library.add",
                payload={"items": [parsed.item.model_dump(mode="json")]},
                rationale=f"Ingest uploaded local PDF {parsed.filename}",
            ),
        )
        return PdfUploadResponse(parsed=parsed, command_result=cmd_res)

    @app.post(
        "/api/v1/workspaces/{workspace_id}/compile",
        response_model=CompileEndpointResponse,
    )
    def compile_workspace(
        workspace_id: str,
        body: CompileRequest,
        user_id: UserIdDep,
    ) -> CompileEndpointResponse:
        ws = repository.get_workspace(user_id, workspace_id)
        command_name = "compiler.build_partial" if body.target_item_id else "compiler.build_full"
        payload: dict[str, object] = {
            "engine": body.engine.value,
            "entry_file": body.entry_file,
            "timeout_seconds": body.timeout_seconds,
        }
        if body.target_item_id is not None:
            payload["target_item_id"] = body.target_item_id

        cmd_res = bus.execute(
            user_id=user_id,
            envelope=CommandEnvelope(
                command_id=f"cmp_{uuid4().hex[:10]}",
                workspace_id=workspace_id,
                actor="human",
                session_id="compiler",
                declared_mode=ws.permission_mode,
                declared_groups=[CapabilityGroup.COMPILER_RUN],
                command=command_name,
                payload=payload,
                rationale=f"Compile workspace via {body.engine.value}",
            ),
        )
        raw_compile = cmd_res.data.get("compile_result")
        compile_res = (
            CompileResult.model_validate(raw_compile)
            if isinstance(raw_compile, dict)
            else None
        )
        return CompileEndpointResponse(command_result=cmd_res, compile_result=compile_res)

    @app.get("/api/v1/workspaces/{workspace_id}/export.zip")
    def export_workspace_zip(
        workspace_id: str,
        user_id: UserIdDep,
        style: Annotated[CitationStyle | None, Query()] = None,
    ) -> Response:
        ws = repository.get_workspace(user_id, workspace_id)
        bundle = build_manuscript_zip_bundle(ws, style=style)
        safe_filename = _SAFE_FILENAME_RE.sub("_", ws.id) or "workspace"
        return Response(
            content=bundle,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{safe_filename}.zip"'},
        )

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
