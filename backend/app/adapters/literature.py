from __future__ import annotations

import re
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader

from backend.app.domain.models import (
    ALLOWED_BIBTEX_ENTRY_TYPES,
    LibraryItem,
    validate_relative_path,
)
from backend.app.services.auto_dafpus import normalize_and_deduplicate_library

_ZOTERO_USER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_DOI_EXTRACT_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")

_OPENALEX_TYPE_MAP: dict[str, str] = {
    "article": "article",
    "journal-article": "article",
    "proceedings-article": "inproceedings",
    "book": "book",
    "book-chapter": "incollection",
    "dissertation": "phdthesis",
    "report": "techreport",
    "preprint": "unpublished",
}

_ZOTERO_TYPE_MAP: dict[str, str] = {
    "journalArticle": "article",
    "conferencePaper": "inproceedings",
    "book": "book",
    "bookSection": "incollection",
    "thesis": "phdthesis",
    "report": "techreport",
    "preprint": "unpublished",
}

_ZOTERO_SKIP_TYPES: frozenset[str] = frozenset({"attachment", "note", "annotation"})


class InvalidPdfError(ValueError):
    """Raised when uploaded PDF bytes violate magic-header, size, or parsing constraints."""


class ParsedPdfResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    filename: str
    page_count: int
    extracted_text: str
    item: LibraryItem


def _safe_entry_type(mapped: str | None) -> str:
    if mapped and mapped in ALLOWED_BIBTEX_ENTRY_TYPES:
        return mapped
    return "misc"


def _extract_year(raw: Any) -> int | None:
    if isinstance(raw, int) and 1900 <= raw <= 2099:
        return raw
    if isinstance(raw, str):
        match = _YEAR_RE.search(raw)
        if match:
            return int(match.group(1))
    return None


class OpenAlexAdapter:
    """Deterministic OpenAlex REST adapter mapping works into normalized LibraryItem records."""

    def __init__(
        self,
        *,
        base_url: str = "https://api.openalex.org",
        mailto: str | None = None,
        client: httpx.Client | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._mailto = mailto
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def search_works(self, query: str, *, per_page: int = 10) -> list[LibraryItem]:
        cleaned_query = query.strip()
        if not cleaned_query:
            raise ValueError("OpenAlex search query must be non-empty.")
        if per_page < 1 or per_page > 50:
            raise ValueError("per_page must be between 1 and 50.")

        params: dict[str, str | int] = {"search": cleaned_query, "per-page": per_page}
        if self._mailto:
            params["mailto"] = self._mailto

        resp = self._client.get(f"{self._base_url}/works", params=params)
        resp.raise_for_status()
        payload = resp.json()
        raw_results = payload.get("results", [])
        if not isinstance(raw_results, list):
            return []

        items: list[LibraryItem] = []
        for work in raw_results:
            if not isinstance(work, dict):
                continue
            title = str(work.get("display_name") or "").strip()
            if not title:
                continue
            authors: list[str] = []
            for authorship in work.get("authorships", []) or []:
                if isinstance(authorship, dict):
                    author_obj = authorship.get("author")
                    if isinstance(author_obj, dict):
                        name = str(author_obj.get("display_name") or "").strip()
                        if name:
                            authors.append(name)

            primary_loc = work.get("primary_location") or {}
            source_obj = primary_loc.get("source") if isinstance(primary_loc, dict) else {}
            venue = (
                str(source_obj.get("display_name") or "").strip()
                if isinstance(source_obj, dict)
                else ""
            )
            url = (
                str(primary_loc.get("landing_page_url") or "").strip() or None
                if isinstance(primary_loc, dict)
                else None
            )
            raw_id = str(work.get("id") or f"oa_{uuid4().hex[:10]}")
            item_id = f"oa_{raw_id.rsplit('/', 1)[-1]}"
            entry_type = _safe_entry_type(
                _OPENALEX_TYPE_MAP.get(str(work.get("type") or "").lower())
            )
            items.append(
                LibraryItem(
                    id=item_id,
                    source="openalex",
                    doi=str(work["doi"]) if work.get("doi") else None,
                    cite_key="",
                    title=title,
                    authors=authors,
                    year=_extract_year(work.get("publication_year")),
                    venue=venue,
                    url=url,
                    entry_type=entry_type,
                )
            )
        return normalize_and_deduplicate_library(items)


class ZoteroV3Adapter:
    """Optional Zotero Web API v3 adapter; API keys are passed per call and never persisted."""

    def __init__(
        self,
        *,
        base_url: str = "https://api.zotero.org",
        client: httpx.Client | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def fetch_user_items(
        self,
        *,
        zotero_user_id: str,
        api_key: str,
        limit: int = 25,
    ) -> list[LibraryItem]:
        if not _ZOTERO_USER_ID_RE.match(zotero_user_id):
            raise ValueError("Invalid zotero_user_id format.")
        if not api_key.strip():
            raise ValueError("Zotero API key must be non-empty.")
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100.")

        resp = self._client.get(
            f"{self._base_url}/users/{zotero_user_id}/items",
            headers={
                "Zotero-API-Version": "3",
                "Zotero-API-Key": api_key.strip(),
            },
            params={"limit": limit, "format": "json"},
        )
        resp.raise_for_status()
        records = resp.json()
        if not isinstance(records, list):
            return []

        items: list[LibraryItem] = []
        for rec in records:
            if not isinstance(rec, dict):
                continue
            data = rec.get("data")
            if not isinstance(data, dict):
                continue
            item_type = str(data.get("itemType") or "")
            if item_type in _ZOTERO_SKIP_TYPES:
                continue
            title = str(data.get("title") or "").strip()
            if not title:
                continue

            authors: list[str] = []
            for creator in data.get("creators", []) or []:
                if not isinstance(creator, dict):
                    continue
                if creator.get("name"):
                    authors.append(str(creator["name"]).strip())
                else:
                    full = f"{creator.get('firstName', '')} {creator.get('lastName', '')}".strip()
                    if full:
                        authors.append(full)

            venue = str(
                data.get("publicationTitle")
                or data.get("proceedingsTitle")
                or data.get("bookTitle")
                or data.get("publisher")
                or ""
            ).strip()
            raw_key = str(rec.get("key") or uuid4().hex[:8])
            items.append(
                LibraryItem(
                    id=f"zot_{raw_key}",
                    source="zotero",
                    doi=str(data["DOI"]).strip() if data.get("DOI") else None,
                    cite_key="",
                    title=title,
                    authors=authors,
                    year=_extract_year(data.get("date")),
                    venue=venue,
                    url=str(data["url"]).strip() if data.get("url") else None,
                    entry_type=_safe_entry_type(_ZOTERO_TYPE_MAP.get(item_type)),
                )
            )
        return normalize_and_deduplicate_library(items)


class PdfIngestionAdapter:
    """Deterministic PDF ingestion with magic-header validation and non-DOI local fallback."""

    def __init__(self, *, max_bytes: int = 20 * 1024 * 1024, max_pages: int = 200) -> None:
        self._max_bytes = max_bytes
        self._max_pages = max_pages

    def ingest_pdf(self, *, filename: str, raw_bytes: bytes) -> ParsedPdfResult:
        safe_filename = validate_relative_path(filename)
        if not safe_filename.lower().endswith(".pdf"):
            raise InvalidPdfError("Uploaded file must have a .pdf extension.")
        if not raw_bytes or len(raw_bytes) > self._max_bytes:
            raise InvalidPdfError(
                f"PDF size must be between 1 and {self._max_bytes} bytes."
            )
        if not raw_bytes.startswith(b"%PDF-"):
            raise InvalidPdfError("Uploaded bytes do not start with a valid %PDF- header.")

        try:
            reader = PdfReader(BytesIO(raw_bytes))
            page_count = len(reader.pages)
            if page_count == 0:
                raise InvalidPdfError("PDF contains zero pages.")
            pages_to_read = reader.pages[: self._max_pages]
            extracted_chunks = [(page.extract_text() or "").strip() for page in pages_to_read]
            extracted_text = "\n".join(chunk for chunk in extracted_chunks if chunk)
            meta: dict[str, Any] = dict(reader.metadata) if reader.metadata else {}
            raw_title = str(meta.get("/Title") or "").strip()
            raw_author = str(meta.get("/Author") or "").strip()
        except InvalidPdfError:
            raise
        except Exception as exc:
            raise InvalidPdfError(f"Failed to parse PDF document: {exc}") from exc

        stem_title = PurePosixPath(safe_filename).stem.replace("_", " ").replace("-", " ").strip()
        title = raw_title or stem_title or "Untitled Local PDF"

        authors: list[str] = []
        if raw_author:
            for part in re.split(r"\s*;\s*|\s+and\s+", raw_author):
                cleaned = part.strip()
                if cleaned:
                    authors.append(cleaned)

        doi_match = _DOI_EXTRACT_RE.search(extracted_text)
        extracted_doi = doi_match.group(1).rstrip(".,;)") if doi_match else None
        year = _extract_year(extracted_text)

        raw_item = LibraryItem(
            id=f"pdf_{uuid4().hex[:10]}",
            source="upload",
            doi=extracted_doi,
            cite_key="",
            title=title,
            authors=authors,
            year=year,
            venue="Local PDF Upload",
            entry_type="article",
        )
        normalized = normalize_and_deduplicate_library([raw_item])[0]
        return ParsedPdfResult(
            filename=safe_filename,
            page_count=page_count,
            extracted_text=extracted_text,
            item=normalized,
        )
