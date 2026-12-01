from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.app.adapters.compiler import (
    CompilerEngine,
    CompileRequest,
    DockerSandboxedCompilerAdapter,
)
from backend.app.adapters.literature import (
    OpenAlexAdapter,
    PdfIngestionAdapter,
    UpstreamLiteratureError,
    ZoteroV3Adapter,
)
from backend.app.adapters.repository import TenantAccessError
from backend.app.adapters.sqlite_repository import SQLiteWorkspaceRepository
from backend.app.adapters.supabase_repository import (
    SupabaseConfig,
    SupabaseWorkspaceRepository,
)
from backend.app.api.app import create_app
from backend.app.domain.models import (
    CapabilityGroup,
    CitationStyle,
    CommandEnvelope,
    PermissionMode,
    WorkspaceFile,
    WorkspaceState,
)
from backend.app.services.command_bus import ApprovalStateError, CommandBus
from backend.app.services.zip_export import build_manuscript_zip_bundle


def _make_pdf(*, title: str, author: str, body: str) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    escaped = body.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_metadata({"/Title": title, "/Author": author})
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


class _RecordingCompilerRunner:
    def __init__(self, *, output_size: int = 16) -> None:
        self.calls: int = 0
        self.last_argv: list[str] = []
        self._output_size = output_size

    def run(self, argv: list[str], *, timeout_seconds: int) -> tuple[int, str, str]:
        self.calls += 1
        self.last_argv = list(argv)
        v_idx = argv.index("-v")
        host_dir = Path(argv[v_idx + 1].split(":", 1)[0])
        (host_dir / "main.pdf").write_bytes(b"%PDF-1.4\n" + b"x" * self._output_size)
        return 0, f"ok ({timeout_seconds}s)", ""


# --- C1: upload_pdf READ_ONLY bypass, streaming byte cap, extracted_text cap ---
def test_c1_upload_pdf_blocks_read_only_and_enforces_streaming_and_text_caps() -> None:
    small_adapter = PdfIngestionAdapter(max_bytes=512, max_extracted_chars=20)
    app = create_app(pdf_ingestion=small_adapter)
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}

    # 1. READ_ONLY denies BEFORE parsing and returns parsed=None
    ro_ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Locked PDF", "permission_mode": "read_only"},
        headers=headers,
    ).json()
    res_ro = client.post(
        f"/api/v1/workspaces/{ro_ws['id']}/library/upload-pdf",
        files={"file": ("evil.pdf", b"not even valid pdf", "application/pdf")},
        headers=headers,
    )
    assert res_ro.status_code == 200
    assert res_ro.json()["command_result"]["decision"] == "denied"
    assert res_ro.json()["parsed"] is None

    # 2. Oversized upload rejected cleanly with 400
    auto_ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Auto PDF", "permission_mode": "auto_pilot"},
        headers=headers,
    ).json()
    oversized = client.post(
        f"/api/v1/workspaces/{auto_ws['id']}/library/upload-pdf",
        files={"file": ("big.pdf", b"%PDF-" + b"A" * 2048, "application/pdf")},
        headers=headers,
    )
    assert oversized.status_code == 400

    # 3. Extracted text cap prevents memory bomb
    large_text_adapter = PdfIngestionAdapter(max_bytes=2 * 1024 * 1024, max_extracted_chars=30)
    pdf_bytes = _make_pdf(title="Long", author="Budi", body="A" * 200)
    parsed = large_text_adapter.ingest_pdf(filename="long.pdf", raw_bytes=pdf_bytes)
    assert len(parsed.extracted_text) <= 30


# --- C2 & L1 & M3: Nested flag injection, extension check, host path redaction, artifact cap ---
def test_c2_m3_l1_compiler_blocks_nested_dash_flags_redacts_host_path_and_caps_output() -> None:
    with pytest.raises(ValidationError):
        CompileRequest(engine=CompilerEngine.TYPST, entry_file="chapters/-evil.typ")
    with pytest.raises(ValidationError):
        CompileRequest(engine=CompilerEngine.TECTONIC, entry_file="chapters/doc.typ")

    ws = WorkspaceState(
        id="ws_1",
        owner_id="user_a",
        title="Test",
        files={
            "f1": WorkspaceFile(id="f1", path="chapters/ch1.tex", format_ext=".tex", content="hi"),
        },
    )
    runner = _RecordingCompilerRunner(output_size=64)
    adapter = DockerSandboxedCompilerAdapter(runner=runner, max_output_bytes=1024)
    res = adapter.compile(ws, CompileRequest(engine=CompilerEngine.TECTONIC))
    assert res.success is True
    # Host temp directory path must NOT leak in CompileResult.command_argv
    assert all("/tmp/tc_compile_" not in arg for arg in res.command_argv)
    assert "--name" in runner.last_argv

    # Oversized compiled artifact rejected cleanly
    big_runner = _RecordingCompilerRunner(output_size=4096)
    capped_adapter = DockerSandboxedCompilerAdapter(runner=big_runner, max_output_bytes=128)
    with pytest.raises(ValueError, match="exceeds maximum"):
        capped_adapter.compile(ws, CompileRequest(engine=CompilerEngine.TECTONIC))


# --- H1 & L2: Supabase RLS composite FK & tighter child table policies ---
def test_h1_l2_supabase_rls_uses_composite_fk_and_non_destructive_child_policies() -> None:
    sql = Path("backend/migrations/001_supabase_rls.sql").read_text(encoding="utf-8")
    assert "UNIQUE (id, owner_id)" in sql
    assert "FOREIGN KEY (workspace_id, owner_id) REFERENCES workspaces(id, owner_id)" in sql
    assert "checkpoints_owner_isolation ON checkpoints\n    FOR ALL" not in sql
    assert "pending_approvals_owner_isolation ON pending_approvals\n    FOR ALL" not in sql


# --- H2: Supabase CAS status=eq.pending, 403 mapping, sanitized errors without secret headers ---
def test_h2_supabase_cas_rls_403_and_header_redaction() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                403,
                json={"code": "42501", "message": "row-level security policy violation"},
            )
        return httpx.Response(200, json=[])

    cfg = SupabaseConfig(
        url="https://demo.supabase.co",
        anon_key=SecretStr("anon_secret_999"),
        access_token=SecretStr("jwt_secret_999"),
    )
    repo = SupabaseWorkspaceRepository(
        config=cfg,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(TenantAccessError) as exc_info:
        repo.get_workspace("user_a", "ws_1")
    # Exception chain must NOT retain httpx.HTTPStatusError / request headers
    assert exc_info.value.__cause__ is None
    assert "jwt_secret_999" not in str(exc_info.value)

    # Invalid PostgREST identifier rejected before hitting transport
    with pytest.raises(ValueError):
        repo.get_workspace("user_a", "ws_1&or=(owner_id.neq.x)")


# --- H3 & M5: Content-Disposition sanitization & X-User-Id validation ---
def test_h3_m5_header_injection_and_invalid_user_id_rejected() -> None:
    app = create_app()
    client = TestClient(app)

    # Invalid X-User-Id with CR/LF or spaces/injections rejected with 401
    bad_hdr = {"X-User-Id": "bad user; DROP"}
    assert client.post("/api/v1/workspaces", json={"title": "x"}, headers=bad_hdr).status_code == 401

    headers = {"X-User-Id": "researcher_1"}
    ws = client.post("/api/v1/workspaces", json={"title": "Export Test"}, headers=headers).json()
    res = client.get(f"/api/v1/workspaces/{ws['id']}/export.zip", headers=headers)
    assert res.status_code == 200
    disp = res.headers["content-disposition"]
    assert disp == f'attachment; filename="{ws["id"]}.zip"'


# --- H4: Pending compile approval under approve_edits actually runs CompilerAdapter on approve ---
def test_h4_approve_edits_compile_executes_real_compiler_on_approval() -> None:
    runner = _RecordingCompilerRunner()
    app = create_app(compiler=DockerSandboxedCompilerAdapter(runner=runner))
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}

    ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Approve Compile", "permission_mode": "approve_edits"},
        headers=headers,
    ).json()
    ws_id = ws["id"]

    pending_resp = client.post(
        f"/api/v1/workspaces/{ws_id}/compile",
        json={"engine": "tectonic"},
        headers=headers,
    )
    assert pending_resp.status_code == 200
    body = pending_resp.json()
    assert body["command_result"]["decision"] == "pending_approval"
    assert body["compile_result"] is None
    assert runner.calls == 0

    apr_id = body["command_result"]["approval_id"]
    resolved = client.post(
        f"/api/v1/workspaces/{ws_id}/approvals/{apr_id}",
        json={"approve": True},
        headers=headers,
    )
    assert resolved.status_code == 200
    res_body = resolved.json()
    assert res_body["decision"] == "executed"
    assert res_body["data"]["compile_result"]["success"] is True
    assert runner.calls == 1


# --- H5: Upstream Zotero/OpenAlex HTTP errors strip Zotero-API-Key and map to 502 ---
def test_h5_upstream_literature_error_strips_zotero_secret_and_maps_502() -> None:
    def failing_zotero(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="Invalid key")

    zotero = ZoteroV3Adapter(client=httpx.Client(transport=httpx.MockTransport(failing_zotero)))
    with pytest.raises(UpstreamLiteratureError) as exc_info:
        zotero.fetch_user_items(zotero_user_id="12345", api_key="TOP_SECRET_ZOT_KEY")
    assert exc_info.value.__cause__ is None
    assert "TOP_SECRET_ZOT_KEY" not in str(exc_info.value)

    # CR/LF in Zotero API key rejected
    with pytest.raises(ValueError):
        zotero.fetch_user_items(zotero_user_id="12345", api_key="key\r\nX-Evil: 1")

    # Over FastAPI, upstream failure returns 502 (not 500)
    app = create_app(zotero=zotero)
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}
    ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Zot Fail", "permission_mode": "auto_pilot"},
        headers=headers,
    ).json()
    resp = client.post(
        f"/api/v1/workspaces/{ws['id']}/library/import/zotero",
        json={"zotero_user_id": "12345"},
        headers={**headers, "X-Zotero-API-Key": "TOP_SECRET_ZOT_KEY"},
    )
    assert resp.status_code == 502
    assert "TOP_SECRET_ZOT_KEY" not in resp.text

    # OpenAlex upstream 500 also raises sanitized UpstreamLiteratureError
    oa = OpenAlexAdapter(
        client=httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(503)))
    )
    with pytest.raises(UpstreamLiteratureError) as oa_exc:
        oa.search_works("transformers")
    assert oa_exc.value.__cause__ is None


# --- M1: SQLite CAS rejects double update and rolls back on BaseException ---
def test_m1_sqlite_cas_and_base_exception_rollback(tmp_path: Path) -> None:
    repo = SQLiteWorkspaceRepository(tmp_path / "m1.db")
    ws = repo.create_workspace(owner_id="user_a", title="Original")

    with pytest.raises(KeyboardInterrupt), repo.transaction():
        repo.save_workspace("user_a", ws.model_copy(update={"title": "Dirty"}))
        raise KeyboardInterrupt("simulated cancel")

    assert repo.get_workspace("user_a", ws.id).title == "Original"

    # CAS check on update_pending_approval rejects second transition
    bus = CommandBus(repo=repo)
    pending = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c1",
            workspace_id=ws.id,
            actor="agent",
            session_id="s1",
            declared_mode=PermissionMode.APPROVE_EDITS,
            declared_groups=[CapabilityGroup.UI_THEME_SETTINGS],
            command="theme.set",
            payload={"theme": "sepia-reading"},
            rationale="cas",
        ),
    )
    assert pending.approval_id is not None
    apr = repo.get_pending_approval("user_a", ws.id, pending.approval_id)
    assert apr is not None
    repo.update_pending_approval("user_a", apr.model_copy(update={"status": "approved"}))
    with pytest.raises(ApprovalStateError):
        repo.update_pending_approval("user_a", apr.model_copy(update={"status": "approved"}))


# --- M2: Reserved references.bib & manifest.json collision hardening ---
def test_m2_reserved_paths_do_not_corrupt_zip_or_compiler_staging() -> None:
    ws = WorkspaceState(
        id="ws_res",
        owner_id="user_a",
        title="Reserved",
        citation_style=CitationStyle.APA7,
        files={
            "f1": WorkspaceFile(id="f1", path="chapters/ch1.tex", format_ext=".tex", content="hi"),
            "f_bib_dir": WorkspaceFile(
                id="f_bib_dir",
                path="references.bib/sneaky.tex",
                format_ext=".tex",
                content="sneaky",
            ),
            "f_bib_case": WorkspaceFile(
                id="f_bib_case",
                path="References.bib",
                format_ext=".bib",
                content="@article{evil, title={injected}}",
            ),
            "f_manifest": WorkspaceFile(
                id="f_manifest",
                path="manifest.json",
                format_ext=".json",
                content='{"fake": true}',
            ),
        },
    )
    bundle = build_manuscript_zip_bundle(ws)
    with zipfile.ZipFile(BytesIO(bundle), "r") as zf:
        names = zf.namelist()
        assert "References.bib" not in names
        assert "references.bib/sneaky.tex" not in names
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["files"].count("manifest.json") == 1
        assert manifest["workspace_id"] == "ws_res"

    runner = _RecordingCompilerRunner()
    adapter = DockerSandboxedCompilerAdapter(runner=runner)
    res = adapter.compile(ws, CompileRequest(engine=CompilerEngine.TECTONIC))
    assert res.success is True


# --- Audit Pass 2: Compiler lock release, UID 10001 rw mount, streaming cap, Dockerfile pins ---
def test_audit2_compile_releases_db_lock_and_preserves_concurrent_edits(tmp_path: Path) -> None:
    repo = SQLiteWorkspaceRepository(tmp_path / "concurrent_compile.db")
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Concurrent Compile",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    bus = CommandBus(repo=repo)
    bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="f_init",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/ch1.tex", "content": "v1"},
            rationale="seed chapter",
        ),
    )

    class _ConcurrentEditingRunner:
        def __init__(self) -> None:
            self.mounted_mode: int | None = None
            self.parent_mode: int | None = None

        def run(self, argv: list[str], *, timeout_seconds: int) -> tuple[int, str, str]:
            v_idx = argv.index("-v")
            host_dir = Path(argv[v_idx + 1].split(":", 1)[0])
            self.mounted_mode = host_dir.stat().st_mode & 0o777
            self.parent_mode = host_dir.parent.stat().st_mode & 0o777
            # Mutate the SAME workspace while compile is in-flight: must NOT deadlock or be lost!
            bus.execute(
                "user_a",
                CommandEnvelope(
                    command_id="f_mid_compile",
                    workspace_id=ws.id,
                    actor="human",
                    session_id="s2",
                    declared_mode=PermissionMode.AUTO_PILOT,
                    declared_groups=[CapabilityGroup.FILES_WRITE],
                    command="fs.create",
                    payload={"path": "chapters/ch2.tex", "content": "saved-during-compile"},
                    rationale="concurrent edit during compile",
                ),
            )
            (host_dir / "main.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            return 0, f"ok ({timeout_seconds}s)", ""

    runner = _ConcurrentEditingRunner()
    bus_with_compiler = CommandBus(
        repo=repo,
        compiler=DockerSandboxedCompilerAdapter(runner=runner),
    )
    res = bus_with_compiler.execute(
        "user_a",
        CommandEnvelope(
            command_id="cmp_1",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.COMPILER_RUN],
            command="compiler.build_full",
            payload={"engine": "tectonic"},
            rationale="compile without holding SQLite write lock",
        ),
    )
    assert res.decision.value == "executed"
    assert runner.mounted_mode == 0o777
    assert runner.parent_mode == 0o700
    final_ws = repo.get_workspace("user_a", ws.id)
    assert any(f.path == "chapters/ch2.tex" for f in final_ws.files.values())
    assert len(final_ws.compiler_logs) == 1
    repo.close()


def test_audit2_literature_streaming_enforces_max_response_bytes_and_dockerfile_has_no_fake_hashes() -> None:
    def oversized_stream(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"results": [' + b" " * 1024 + b"]}")

    oa = OpenAlexAdapter(
        client=httpx.Client(transport=httpx.MockTransport(oversized_stream)),
        max_response_bytes=128,
    )
    with pytest.raises(UpstreamLiteratureError, match="exceeded size limit"):
        oa.search_works("transformers")

    zot = ZoteroV3Adapter(
        client=httpx.Client(transport=httpx.MockTransport(oversized_stream)),
        max_response_bytes=128,
    )
    with pytest.raises(UpstreamLiteratureError, match="exceeded size limit"):
        zot.fetch_user_items(zotero_user_id="12345", api_key="secret_zot_key")

    df = Path("docker/compiler/Dockerfile").read_text(encoding="utf-8")
    assert "e9f0c9f9e9e9" not in df
    assert "a1b2c3d4a1b2c3d4" not in df
    assert 'test -n "${TECTONIC_SHA256}"' in df
    assert 'test -n "${TYPST_SHA256}"' in df
