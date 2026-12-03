from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.app.adapters.compiler import DockerSandboxedCompilerAdapter
from backend.app.adapters.literature import (
    OpenAlexAdapter,
    PdfIngestionAdapter,
    ZoteroV3Adapter,
)
from backend.app.adapters.sqlite_repository import SQLiteWorkspaceRepository
from backend.app.api.app import create_app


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


class _FakeDockerRunner:
    def __init__(self) -> None:
        self.calls: int = 0

    def run(self, argv: list[str], *, timeout_seconds: int) -> tuple[int, str, str]:
        self.calls += 1
        v_idx = argv.index("-v")
        host_dir = Path(argv[v_idx + 1].split(":", 1)[0])
        (host_dir / "main.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        return 0, f"ok ({timeout_seconds}s)", ""


def test_phase2_full_pipeline_sqlite_literature_pdf_compile_and_zip_export(
    tmp_path: Path,
) -> None:
    repo = SQLiteWorkspaceRepository(tmp_path / "phase2.db")

    def oa_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "https://openalex.org/W1",
                        "display_name": "Attention Is All You Need",
                        "publication_year": 2017,
                        "doi": "https://doi.org/10.48550/arXiv.1706.03762",
                        "authorships": [{"author": {"display_name": "Ashish Vaswani"}}],
                        "primary_location": {"source": {"display_name": "NeurIPS"}},
                        "type": "article",
                    }
                ]
            },
        )

    def zot_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["zotero-api-key"] == "zot_runtime_secret"
        return httpx.Response(
            200,
            json=[
                {
                    "key": "Z1",
                    "data": {
                        "itemType": "journalArticle",
                        "title": "Unused Zotero Paper",
                        "creators": [
                            {"creatorType": "author", "firstName": "Ani", "lastName": "Wijaya"}
                        ],
                        "date": "2023",
                        "publicationTitle": "Jurnal X",
                    },
                }
            ],
        )

    docker_runner = _FakeDockerRunner()
    app = create_app(
        repo=repo,
        openalex=OpenAlexAdapter(client=httpx.Client(transport=httpx.MockTransport(oa_handler))),
        zotero=ZoteroV3Adapter(client=httpx.Client(transport=httpx.MockTransport(zot_handler))),
        pdf_ingestion=PdfIngestionAdapter(),
        compiler=DockerSandboxedCompilerAdapter(runner=docker_runner),
    )
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}

    # 1. Create workspace in auto_pilot
    ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Skripsi Phase 2", "permission_mode": "auto_pilot"},
        headers=headers,
    ).json()
    ws_id = ws["id"]

    # 2. Import from OpenAlex + Zotero (secret header never stored in audit logs!)
    oa_res = client.post(
        f"/api/v1/workspaces/{ws_id}/library/import/openalex",
        json={"query": "attention", "per_page": 5},
        headers=headers,
    )
    assert oa_res.status_code == 200
    assert oa_res.json()["command_result"]["decision"] == "executed"

    zot_res = client.post(
        f"/api/v1/workspaces/{ws_id}/library/import/zotero",
        json={"zotero_user_id": "12345", "limit": 10},
        headers={**headers, "X-Zotero-API-Key": "zot_runtime_secret"},
    )
    assert zot_res.status_code == 200
    assert zot_res.json()["command_result"]["decision"] == "executed"

    # Secret must NEVER leak into persisted audit logs or workspace JSON
    ws_json = client.get(f"/api/v1/workspaces/{ws_id}", headers=headers).text
    assert "zot_runtime_secret" not in ws_json
    for log in repo.list_audit_logs("researcher_1", ws_id):
        assert "zot_runtime_secret" not in log.model_dump_json()

    # 3. Upload local non-DOI PDF
    pdf_bytes = _make_pdf(
        title="Analisis Skripsi Lokal",
        author="Budi Santoso",
        body="Laporan lokal tahun 2025 tanpa DOI.",
    )
    up_res = client.post(
        f"/api/v1/workspaces/{ws_id}/library/upload-pdf",
        files={"file": ("santoso_local.pdf", pdf_bytes, "application/pdf")},
        headers=headers,
    )
    assert up_res.status_code == 200
    assert up_res.json()["parsed"]["item"]["cite_key"] == "santoso2025"

    # 4. Write chapter citing vaswani2017 & santoso2025 (leaving wijaya2023 uncited)
    f_res = client.post(
        f"/api/v1/workspaces/{ws_id}/commands",
        json={
            "command_id": "c_ch1",
            "workspace_id": ws_id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["files.write"],
            "command": "fs.create",
            "payload": {
                "path": "chapters/01_intro.tex",
                "content": r"Rujukan \cite{vaswani2017, santoso2025}.",
            },
            "rationale": "chapter 1",
        },
        headers=headers,
    ).json()
    t_res = client.post(
        f"/api/v1/workspaces/{ws_id}/commands",
        json={
            "command_id": "c_tl1",
            "workspace_id": ws_id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["timeline.write"],
            "command": "timeline.add",
            "payload": {"title": "Bab 1", "linked_file_id": f_res["data"]["file_id"]},
            "rationale": "add ch1",
        },
        headers=headers,
    ).json()

    # 5. Policy-gated partial compile
    comp_res = client.post(
        f"/api/v1/workspaces/{ws_id}/compile",
        json={"engine": "tectonic", "target_item_id": t_res["data"]["item_id"]},
        headers=headers,
    )
    assert comp_res.status_code == 200
    comp_body = comp_res.json()
    assert comp_body["command_result"]["decision"] == "executed"
    assert comp_body["compile_result"]["success"] is True
    assert docker_runner.calls == 1

    # 6. 1-Click .zip export contains Strict Cited-Only references.bib
    zip_res = client.get(f"/api/v1/workspaces/{ws_id}/export.zip", headers=headers)
    assert zip_res.status_code == 200
    assert zip_res.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(BytesIO(zip_res.content), "r") as zf:
        bib = zf.read("references.bib").decode("utf-8")
        assert "vaswani2017" in bib
        assert "santoso2025" in bib
        assert "wijaya2023" not in bib


def test_phase2_routes_enforce_policy_gate_and_tenant_isolation_before_external_calls() -> None:
    external_calls = 0

    def fail_if_called(_request: httpx.Request) -> httpx.Response:
        nonlocal external_calls
        external_calls += 1
        return httpx.Response(200, json={"results": []})

    docker_runner = _FakeDockerRunner()
    app = create_app(
        openalex=OpenAlexAdapter(
            client=httpx.Client(transport=httpx.MockTransport(fail_if_called))
        ),
        compiler=DockerSandboxedCompilerAdapter(runner=docker_runner),
    )
    client = TestClient(app)
    owner = {"X-User-Id": "user_a"}
    intruder = {"X-User-Id": "intruder"}

    ro_ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Locked WS", "permission_mode": "read_only"},
        headers=owner,
    ).json()
    ws_id = ro_ws["id"]

    # Intruder gets 403 BEFORE OpenAlex or Docker or Zip is ever invoked
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/library/import/openalex",
            json={"query": "test"},
            headers=intruder,
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/workspaces/{ws_id}/export.zip", headers=intruder).status_code == 403
    assert external_calls == 0

    # Owner in READ_ONLY cannot compile -> denied by Policy Gate, Docker NEVER invoked
    comp_ro = client.post(
        f"/api/v1/workspaces/{ws_id}/compile",
        json={"engine": "tectonic"},
        headers=owner,
    )
    assert comp_ro.status_code == 200
    assert comp_ro.json()["command_result"]["decision"] == "denied"
    assert comp_ro.json()["compile_result"] is None
    assert docker_runner.calls == 0
