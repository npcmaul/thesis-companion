from __future__ import annotations

import re
import unicodedata

from pydantic import BaseModel, ConfigDict

from backend.app.domain.models import CitationStyle, LibraryItem

_CITE_COMMAND_RE = re.compile(
    r"\\(?:cite|citep|citet|parencite|textcite)"
    r"(?:\[[^\]]*\]){0,2}"
    r"\{([^}]+)\}"
)
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_WHITESPACE_RE = re.compile(r"\s+")


def _strip_latex_comment(line: str) -> str:
    """Remove unescaped '%' comments from a single LaTeX line."""
    for idx, ch in enumerate(line):
        if ch == "%" and (idx == 0 or line[idx - 1] != "\\"):
            return line[:idx]
    return line


def extract_cited_keys(tex_contents: list[str]) -> list[str]:
    """Extract unique citation keys in order of first appearance across LaTeX sources."""
    seen: set[str] = set()
    ordered: list[str] = []
    for content in tex_contents:
        cleaned_lines = "\n".join(_strip_latex_comment(line) for line in content.splitlines())
        for match in _CITE_COMMAND_RE.finditer(cleaned_lines):
            raw_keys = match.group(1)
            for token in raw_keys.split(","):
                key = token.strip()
                if key and key not in seen:
                    seen.add(key)
                    ordered.append(key)
    return ordered


def _collapse_ws(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip()


def _ascii_slug(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    return _NON_ALNUM_RE.sub("", ascii_only)


def _normalize_doi(doi: str | None) -> str | None:
    if doi is None:
        return None
    stripped = _collapse_ws(doi)
    if not stripped:
        return None
    return _DOI_PREFIX_RE.sub("", stripped).strip().lower()


def _first_author_surname(authors: list[str]) -> str:
    if not authors:
        return "anon"
    first = _collapse_ws(authors[0])
    if not first:
        return "anon"
    surname = first.split(",", 1)[0].strip() if "," in first else first.split()[-1]
    slug = _ascii_slug(surname)
    return slug or "anon"


def _collision_suffix(index: int) -> str:
    """Return '' for index 0, 'b' for 1, 'c' for 2, ..., 'z' for 25, then 'aa', 'ab', ..."""
    if index == 0:
        return ""
    if index <= 25:
        return chr(ord("a") + index)
    n = index - 26
    chars: list[str] = []
    while True:
        chars.append(chr(ord("a") + (n % 26)))
        n = n // 26 - 1
        if n < 0:
            break
    return "a" + "".join(reversed(chars))


def normalize_and_deduplicate_library(items: list[LibraryItem]) -> list[LibraryItem]:
    """Clean metadata, deduplicate by DOI or (title, surname, year), and assign unique cite keys."""
    deduped: list[LibraryItem] = []
    seen_dois: set[str] = set()
    seen_signatures: set[tuple[str, str, int | None]] = set()
    used_keys: set[str] = set()

    for raw in items:
        clean_title = _collapse_ws(raw.title)
        clean_authors = [_collapse_ws(a) for a in raw.authors if _collapse_ws(a)]
        clean_venue = _collapse_ws(raw.venue)
        norm_doi = _normalize_doi(raw.doi)
        surname = _first_author_surname(clean_authors)
        title_sig = _ascii_slug(clean_title)
        signature = (title_sig, surname, raw.year)

        if norm_doi is not None:
            if norm_doi in seen_dois:
                continue
            seen_dois.add(norm_doi)
        elif signature in seen_signatures:
            continue
        seen_signatures.add(signature)

        preferred = _ascii_slug(raw.cite_key) if raw.cite_key.strip() else ""
        if preferred:
            base_key = preferred
        else:
            year_part = str(raw.year) if raw.year is not None else "nd"
            base_key = f"{surname}{year_part}"

        suffix_idx = 0
        candidate = base_key
        while candidate in used_keys:
            suffix_idx += 1
            candidate = f"{base_key}{_collision_suffix(suffix_idx)}"
        used_keys.add(candidate)

        deduped.append(
            raw.model_copy(
                update={
                    "doi": norm_doi,
                    "cite_key": candidate,
                    "title": clean_title,
                    "authors": clean_authors,
                    "venue": clean_venue,
                }
            )
        )

    return deduped


def _format_bibtex_entry(item: LibraryItem) -> str:
    authors = " and ".join(item.authors) if item.authors else "Anonymous"
    lines = [
        f"@{item.entry_type}{{{item.cite_key},",
        f"  author = {{{authors}}},",
        f"  title = {{{item.title}}},",
    ]
    if item.year is not None:
        lines.append(f"  year = {{{item.year}}},")
    if item.venue:
        lines.append(f"  journal = {{{item.venue}}},")
    if item.doi:
        lines.append(f"  doi = {{{item.doi}}},")
    if item.url:
        lines.append(f"  url = {{{item.url}}},")
    lines.append("}")
    return "\n".join(lines)


def _format_apa_author(name: str) -> str:
    parts = name.split()
    if len(parts) == 1:
        return parts[0]
    surname = parts[-1]
    initials = " ".join(f"{p[0].upper()}." for p in parts[:-1] if p)
    return f"{surname}, {initials}"


def _format_entry_line(item: LibraryItem, style: CitationStyle, index: int) -> str:
    year_str = str(item.year) if item.year is not None else "n.d."
    venue_part = f" {item.venue}." if item.venue else ""
    doi_part = f" https://doi.org/{item.doi}" if item.doi else ""

    if style == CitationStyle.IEEE:
        authors = ", ".join(item.authors) if item.authors else "Anonymous"
        return f'[{index}] {authors}, "{item.title},"{venue_part} {year_str}.{doi_part}'.strip()

    if style == CitationStyle.CHICAGO:
        authors = ", ".join(item.authors) if item.authors else "Anonymous"
        return f'{authors}. {year_str}. "{item.title}."{venue_part}{doi_part}'.strip()

    if style == CitationStyle.HARVARD:
        authors = ", ".join(_format_apa_author(a) for a in item.authors) or "Anonymous"
        return f"{authors} ({year_str}) '{item.title}',{venue_part}{doi_part}".strip()

    # APA7 default (and custom_csl fallback)
    authors = ", ".join(_format_apa_author(a) for a in item.authors) or "Anonymous"
    return f"{authors} ({year_str}). {item.title}.{venue_part}{doi_part}".strip()


class DafpusBuildResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    style: CitationStyle
    cited_items: list[LibraryItem]
    uncited_keys: list[str]
    missing_keys: list[str]
    bibtex: str
    formatted_entries: list[str]


def build_strict_cited_dafpus(
    items: list[LibraryItem],
    tex_contents: list[str],
    style: CitationStyle = CitationStyle.APA7,
) -> DafpusBuildResult:
    """Build a Strict Cited-Only bibliography (uncited items never leak into output)."""
    normalized = normalize_and_deduplicate_library(items)
    by_key = {item.cite_key: item for item in normalized}
    cited_order = extract_cited_keys(tex_contents)

    cited_items: list[LibraryItem] = []
    missing_keys: list[str] = []
    cited_key_set: set[str] = set()

    for key in cited_order:
        if key in by_key:
            cited_items.append(by_key[key])
            cited_key_set.add(key)
        else:
            missing_keys.append(key)

    if style != CitationStyle.IEEE:
        cited_items.sort(
            key=lambda item: (
                _first_author_surname(item.authors),
                item.year if item.year is not None else 9999,
                item.title.lower(),
                item.cite_key,
            )
        )

    uncited_keys = [item.cite_key for item in normalized if item.cite_key not in cited_key_set]
    bibtex = "\n\n".join(_format_bibtex_entry(item) for item in cited_items)
    formatted_entries = [
        _format_entry_line(item, style, idx) for idx, item in enumerate(cited_items, start=1)
    ]

    return DafpusBuildResult(
        style=style,
        cited_items=cited_items,
        uncited_keys=uncited_keys,
        missing_keys=missing_keys,
        bibtex=bibtex,
        formatted_entries=formatted_entries,
    )
