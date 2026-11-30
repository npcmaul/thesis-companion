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
_UNICODE_NON_WORD_RE = re.compile(r"[^\w]+", re.UNICODE)
_SAFE_CITE_KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
_WHITESPACE_RE = re.compile(r"\s+")

_BIBTEX_ESCAPE_MAP: dict[str, str] = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "%": r"\%",
    "#": r"\#",
    "&": r"\&",
    "$": r"\$",
    "_": r"\_",
    "^": r"\^{}",
    "~": r"\~{}",
}


def _strip_latex_comment(line: str) -> str:
    """Remove unescaped '%' comments from a single LaTeX line.

    A '%' is escaped if and only if preceded by an odd number of consecutive backslashes.
    """
    for idx, ch in enumerate(line):
        if ch == "%":
            backslashes = 0
            pos = idx - 1
            while pos >= 0 and line[pos] == "\\":
                backslashes += 1
                pos -= 1
            if backslashes % 2 == 0:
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


def _unicode_signature(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return _UNICODE_NON_WORD_RE.sub("", normalized)


def _normalize_doi(doi: str | None) -> str | None:
    if doi is None:
        return None
    stripped = _collapse_ws(doi)
    if not stripped:
        return None
    return _DOI_PREFIX_RE.sub("", stripped).strip().lower()


def _normalize_url(url: str | None) -> str | None:
    if url is None:
        return None
    # Reject/strip CR/LF injection lines after whitespace splitting; keep first clean URL token
    first_line = url.splitlines()[0] if url.splitlines() else ""
    cleaned = _collapse_ws(first_line)
    return cleaned or None


def _first_author_surname_raw(authors: list[str]) -> str:
    if not authors:
        return ""
    first = _collapse_ws(authors[0])
    if not first:
        return ""
    return first.split(",", 1)[0].strip() if "," in first else first.split()[-1]


def _first_author_surname(authors: list[str]) -> str:
    raw = _first_author_surname_raw(authors)
    slug = _ascii_slug(raw)
    return slug or "anon"


def _collision_suffix(index: int) -> str:
    """Return '' for 0, 'b'..'z' for 1..25, 'aa'..'az','ba'..'zz',... for >=26."""
    if index == 0:
        return ""
    if index <= 25:
        return chr(ord("a") + index)
    n = index - 26
    # Standard 2+ letter base-26 sequence starting at 'aa'
    length = 2
    block = 26**length
    while n >= block:
        n -= block
        length += 1
        block = 26**length
    chars: list[str] = []
    for _ in range(length):
        chars.append(chr(ord("a") + (n % 26)))
        n //= 26
    return "".join(reversed(chars))


def _escape_bibtex_value(value: str) -> str:
    collapsed = _collapse_ws(value)
    return "".join(_BIBTEX_ESCAPE_MAP.get(ch, ch) for ch in collapsed)


def _sanitize_bibtex_raw_identifier(value: str) -> str:
    """Sanitize DOI/URL fields against BibTeX brace/comment breakout."""
    cleaned = _collapse_ws(value)
    for bad in ("{", "}", "%", "\\"):
        cleaned = cleaned.replace(bad, "")
    return cleaned


def normalize_and_deduplicate_library(items: list[LibraryItem]) -> list[LibraryItem]:
    """Clean metadata, deduplicate order-independently, and assign unique cite keys."""
    deduped: list[LibraryItem] = []
    doi_to_index: dict[str, int] = {}
    sig_to_index: dict[tuple[str, str, int | None], int] = {}
    used_keys: set[str] = set()

    for raw in items:
        clean_title = _collapse_ws(raw.title)
        clean_authors = [_collapse_ws(a) for a in raw.authors if _collapse_ws(a)]
        clean_venue = _collapse_ws(raw.venue)
        norm_doi = _normalize_doi(raw.doi)
        norm_url = _normalize_url(raw.url)

        surname_ascii = _first_author_surname(clean_authors)
        surname_sig = _unicode_signature(_first_author_surname_raw(clean_authors)) or "anon"
        title_sig = _unicode_signature(clean_title)
        signature = (title_sig, surname_sig, raw.year)

        existing_idx: int | None = None
        if norm_doi is not None and norm_doi in doi_to_index:
            existing_idx = doi_to_index[norm_doi]
        elif signature in sig_to_index:
            existing_idx = sig_to_index[signature]

        if existing_idx is not None:
            # Enrich earlier non-DOI record if a matching DOI record arrives later
            prev = deduped[existing_idx]
            if prev.doi is None and norm_doi is not None:
                deduped[existing_idx] = prev.model_copy(update={"doi": norm_doi})
                doi_to_index[norm_doi] = existing_idx
            continue

        raw_key = raw.cite_key.strip()
        if raw_key and _SAFE_CITE_KEY_RE.match(raw_key):
            base_key = raw_key
        else:
            preferred = _ascii_slug(raw_key) if raw_key else ""
            if preferred:
                base_key = preferred
            else:
                year_part = str(raw.year) if raw.year is not None else "nd"
                base_key = f"{surname_ascii}{year_part}"

        suffix_idx = 0
        candidate = base_key
        while candidate in used_keys:
            suffix_idx += 1
            candidate = f"{base_key}{_collision_suffix(suffix_idx)}"
        used_keys.add(candidate)

        idx = len(deduped)
        if norm_doi is not None:
            doi_to_index[norm_doi] = idx
        sig_to_index[signature] = idx

        deduped.append(
            raw.model_copy(
                update={
                    "doi": norm_doi,
                    "url": norm_url,
                    "cite_key": candidate,
                    "title": clean_title,
                    "authors": clean_authors,
                    "venue": clean_venue,
                }
            )
        )

    return deduped


def _format_bibtex_entry(item: LibraryItem) -> str:
    escaped_authors = (
        " and ".join(_escape_bibtex_value(a) for a in item.authors)
        if item.authors
        else "Anonymous"
    )
    lines = [
        f"@{item.entry_type}{{{item.cite_key},",
        f"  author = {{{escaped_authors}}},",
        f"  title = {{{_escape_bibtex_value(item.title)}}},",
    ]
    if item.year is not None:
        lines.append(f"  year = {{{item.year}}},")
    if item.venue:
        lines.append(f"  journal = {{{_escape_bibtex_value(item.venue)}}},")
    if item.doi:
        lines.append(f"  doi = {{{_sanitize_bibtex_raw_identifier(item.doi)}}},")
    if item.url:
        lines.append(f"  url = {{{_sanitize_bibtex_raw_identifier(item.url)}}},")
    lines.append("}")
    return "\n".join(lines)


def _format_apa_author(name: str) -> str:
    cleaned = _collapse_ws(name)
    if "," in cleaned:
        surname, given = (part.strip() for part in cleaned.split(",", 1))
        initials = " ".join(f"{p[0].upper()}." for p in given.split() if p)
        return f"{surname}, {initials}" if initials else surname
    parts = cleaned.split()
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
