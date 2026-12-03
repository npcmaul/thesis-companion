from __future__ import annotations

from io import BytesIO

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.app.adapters.literature import (
    InvalidPdfError,
    OpenAlexAdapter,
    PdfIngestionAdapter,
    ZoteroV3Adapter,
)
from backend.app.domain.models import InvalidPathError
from backend.app.services.auto_dafpus import normalize_and_deduplicate_library


def _make_pdf_bytes(*, title: str, author: str, body: str) -> bytes:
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


def test_openalex_adapter_parses_works_and_normalizes_metadata() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/works"
        assert request.url.params["search"] == "transformer attention"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "https://openalex.org/W123",
                        "display_name": "Attention Is All You Need",
                        "publication_year": 2017,
                        "doi": "https://doi.org/10.48550/arXiv.1706.03762",
                        "authorships": [
                            {"author": {"display_name": "Ashish Vaswani"}},
                            {"author": {"display_name": "Noam Shazeer"}},
                        ],
                        "primary_location": {
                            "source": {"display_name": "NeurIPS"},
                            "landing_page_url": "https://arxiv.org/abs/1706.03762",
                        },
                        "type": "article",
                    }
                ]
            },
        )

    adapter = OpenAlexAdapter(client=httpx.Client(transport=httpx.MockTransport(handler)))
    items = adapter.search_works("transformer attention", per_page=5)
    assert len(items) == 1
    assert items[0].source == "openalex"
    assert items[0].cite_key == "vaswani2017"
    assert items[0].doi == "10.48550/arxiv.1706.03762"
    assert items[0].venue == "NeurIPS"

    with pytest.raises(ValueError):
        adapter.search_works("   ")


def test_zotero_v3_adapter_sends_v3_headers_and_filters_attachments() -> None:
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        assert request.url.path == "/users/998877/items"
        return httpx.Response(
            200,
            json=[
                {
                    "key": "ZITEM1",
                    "data": {
                        "itemType": "conferencePaper",
                        "title": "Zero-Trust Thesis Orchestration",
                        "creators": [
                            {"creatorType": "author", "firstName": "Budi", "lastName": "Santoso"}
                        ],
                        "date": "2025-05-10",
                        "proceedingsTitle": "ICSE",
                        "DOI": "10.1145/999999",
                        "url": "https://example.org/icse",
                    },
                },
                {
                    "key": "ZATT1",
                    "data": {
                        "itemType": "attachment",
                        "title": "Full Text PDF",
                    },
                },
            ],
        )

    adapter = ZoteroV3Adapter(client=httpx.Client(transport=httpx.MockTransport(handler)))
    items = adapter.fetch_user_items(zotero_user_id="998877", api_key="secret_zotero_key")
    assert seen_headers["zotero-api-version"] == "3"
    assert seen_headers["zotero-api-key"] == "secret_zotero_key"
    assert len(items) == 1
    assert items[0].source == "zotero"
    assert items[0].entry_type == "inproceedings"
    assert items[0].cite_key == "santoso2025"
    assert "secret_zotero_key" not in items[0].model_dump_json()

    # Path injection in zotero_user_id rejected
    with pytest.raises(ValueError):
        adapter.fetch_user_items(zotero_user_id="../admin", api_key="secret")


def test_pdf_ingestion_extracts_doi_and_non_doi_local_pdfs_deterministically() -> None:
    adapter = PdfIngestionAdapter(max_bytes=2 * 1024 * 1024)

    pdf_with_doi = _make_pdf_bytes(
        title="Neural Citation Networks",
        author="Siti Rahmawati",
        body="Published in 2024. DOI: 10.1145/3600001.3600002. Abstract text here.",
    )
    parsed_doi = adapter.ingest_pdf(filename="library/rahmawati2024.pdf", raw_bytes=pdf_with_doi)
    assert parsed_doi.item.doi == "10.1145/3600001.3600002"
    assert parsed_doi.item.year == 2024
    assert parsed_doi.item.authors == ["Siti Rahmawati"]
    assert parsed_doi.page_count == 1
    assert "Abstract text here" in parsed_doi.extracted_text

    # Two Indonesian non-DOI local PDFs -> collision-safe keys santoso2025 & santoso2025b
    pdf_local_1 = _make_pdf_bytes(
        title="Analisis Pembelajaran Mesin di Indonesia",
        author="Budi Santoso",
        body="Prosiding 2025 tanpa DOI.",
    )
    pdf_local_2 = _make_pdf_bytes(
        title="Optimasi Tata Letak Skripsi",
        author="Budi Santoso",
        body="Laporan lokal 2025 tanpa DOI.",
    )
    p1 = adapter.ingest_pdf(filename="library/santoso_a.pdf", raw_bytes=pdf_local_1)
    p2 = adapter.ingest_pdf(filename="library/santoso_b.pdf", raw_bytes=pdf_local_2)
    assert p1.item.doi is None
    assert p2.item.doi is None

    normalized = normalize_and_deduplicate_library([p1.item, p2.item])
    assert [i.cite_key for i in normalized] == ["santoso2025", "santoso2025b"]


def test_pdf_ingestion_rejects_hostile_inputs() -> None:
    adapter = PdfIngestionAdapter(max_bytes=1024)

    with pytest.raises(InvalidPathError):
        adapter.ingest_pdf(filename="../escape.pdf", raw_bytes=b"%PDF-1.4\n...")

    with pytest.raises(InvalidPdfError):
        adapter.ingest_pdf(filename="library/fake.pdf", raw_bytes=b"<html>not a pdf</html>")

    with pytest.raises(InvalidPdfError):
        adapter.ingest_pdf(filename="library/huge.pdf", raw_bytes=b"%PDF-" + b"0" * 2048)
