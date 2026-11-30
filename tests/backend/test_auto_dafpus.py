from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from backend.app.domain.models import CitationStyle, LibraryItem
from backend.app.services.auto_dafpus import (
    build_strict_cited_dafpus,
    extract_cited_keys,
    normalize_and_deduplicate_library,
)


def test_extract_cited_keys_handles_commands_optional_args_and_comments() -> None:
    tex = [
        (
            "% \\cite{commented_out}\n"
            "Intro \\cite{vaswani2017, santoso2025} and \\citep[p. 4]{santoso2025, lecun2015}.\n"
            "Also \\parencite[see][ch. 2]{bengio2013} and \\textcite{vaswani2017}."
        ),
        "Second chapter \\citet{hinton2006} % \\cite{ignored_inline}",
    ]
    assert extract_cited_keys(tex) == [
        "vaswani2017",
        "santoso2025",
        "lecun2015",
        "bengio2013",
        "hinton2006",
    ]


def test_non_doi_local_pdfs_get_unique_cite_keys_and_strict_cited_only_output() -> None:
    items = [
        LibraryItem(
            id="l1",
            source="upload",
            doi=None,
            cite_key="",
            title="Analisis Pembelajaran Mesin di Indonesia",
            authors=["Budi Santoso"],
            year=2025,
            venue="Jurnal Nasional",
        ),
        LibraryItem(
            id="l2",
            source="upload",
            doi=None,
            cite_key="",
            title="Optimasi Tata Letak Skripsi",
            authors=["Budi Santoso"],
            year=2025,
            venue="Prosiding Lokal",
        ),
        LibraryItem(
            id="l3",
            source="openalex",
            doi="10.1000/abc",
            cite_key="",
            title="Attention Is All You Need",
            authors=["Ashish Vaswani"],
            year=2017,
            venue="NeurIPS",
        ),
    ]
    cleaned = normalize_and_deduplicate_library(items)
    keys = [i.cite_key for i in cleaned]
    assert keys == ["santoso2025", "santoso2025b", "vaswani2017"]

    result = build_strict_cited_dafpus(
        cleaned,
        tex_contents=[
            r"Metode ini merujuk pada \cite{vaswani2017, santoso2025} dan \citep{ghost2099}."
        ],
        style=CitationStyle.APA7,
    )
    assert [i.cite_key for i in result.cited_items] == ["santoso2025", "vaswani2017"]
    assert result.uncited_keys == ["santoso2025b"]
    assert result.missing_keys == ["ghost2099"]
    assert "santoso2025b" not in result.bibtex
    assert all("santoso2025b" not in line for line in result.formatted_entries)
    assert len(result.formatted_entries) == 2


def test_deduplication_by_doi_and_non_doi_title_author_year() -> None:
    items = [
        LibraryItem(
            id="l1",
            source="openalex",
            doi="https://doi.org/10.1000/XYZ",
            cite_key="",
            title="Attention Is All You Need",
            authors=["Ashish Vaswani"],
            year=2017,
            venue="NeurIPS",
        ),
        LibraryItem(
            id="l2",
            source="zotero",
            doi="10.1000/xyz",
            cite_key="",
            title="  attention is all you need  ",
            authors=["Ashish Vaswani"],
            year=2017,
            venue="NeurIPS",
        ),
        LibraryItem(
            id="l3",
            source="upload",
            doi=None,
            cite_key="",
            title="  Metode   Riset Lokal  ",
            authors=["Siti Rahmawati"],
            year=2024,
            venue="Jurnal Ilmu Komputer",
        ),
        LibraryItem(
            id="l4",
            source="upload",
            doi=None,
            cite_key="",
            title="metode riset lokal",
            authors=["Siti Rahmawati"],
            year=2024,
            venue="Jurnal Ilmu Komputer",
        ),
    ]
    cleaned = normalize_and_deduplicate_library(items)
    assert len(cleaned) == 2
    assert [c.cite_key for c in cleaned] == ["vaswani2017", "rahmawati2024"]
    assert cleaned[0].doi == "10.1000/xyz"
    assert cleaned[1].title == "Metode Riset Lokal"


def test_ieee_style_sorts_by_order_of_first_citation() -> None:
    items = normalize_and_deduplicate_library(
        [
            LibraryItem(
                id="l1",
                source="upload",
                doi=None,
                cite_key="",
                title="Alpha Paper",
                authors=["Andi Alpha"],
                year=2023,
                venue="Conf A",
            ),
            LibraryItem(
                id="l2",
                source="upload",
                doi=None,
                cite_key="",
                title="Zeta Paper",
                authors=["Zaki Zeta"],
                year=2024,
                venue="Conf Z",
            ),
        ]
    )
    res_ieee = build_strict_cited_dafpus(
        items,
        tex_contents=[r"First \cite{zeta2024}, then \cite{alpha2023}."],
        style=CitationStyle.IEEE,
    )
    assert [i.cite_key for i in res_ieee.cited_items] == ["zeta2024", "alpha2023"]
    assert res_ieee.formatted_entries[0].startswith("[1]")
    assert res_ieee.formatted_entries[1].startswith("[2]")


@given(
    n_items=st.integers(min_value=1, max_value=6),
    cited_indices=st.lists(st.integers(min_value=0, max_value=5), unique=True),
)
def test_property_strict_cited_only_never_leaks_uncited_items(
    n_items: int,
    cited_indices: list[int],
) -> None:
    items = [
        LibraryItem(
            id=f"l{i}",
            source="upload",
            doi=None,
            cite_key="",
            title=f"Unique Study Number {i}",
            authors=["Budi Santoso"],
            year=2025,
            venue="Jurnal",
        )
        for i in range(n_items)
    ]
    cleaned = normalize_and_deduplicate_library(items)
    keys = [c.cite_key for c in cleaned]
    assert len(keys) == len(set(keys))

    valid_cited = [keys[i] for i in cited_indices if i < n_items]
    tex = [f"Text \\cite{{{', '.join(valid_cited)}}}"] if valid_cited else ["No citations."]
    res = build_strict_cited_dafpus(cleaned, tex, style=CitationStyle.APA7)

    cited_set = {c.cite_key for c in res.cited_items}
    assert cited_set == set(valid_cited)
    for uncited_key in res.uncited_keys:
        assert uncited_key not in cited_set
        assert f"{{{uncited_key}," not in res.bibtex
