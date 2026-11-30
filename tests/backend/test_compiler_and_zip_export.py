from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.adapters.compiler import (
    CompilerEngine,
    CompileRequest,
    DockerSandboxedCompilerAdapter,
)
from backend.app.domain.models import (
    CitationStyle,
    LibraryItem,
    TimelineItem,
    WorkspaceFile,
    WorkspaceState,
)
from backend.app.services.zip_export import build_manuscript_zip_bundle


class _RecordingRunner:
    def __init__(self, *, exit_code: int = 0) -> None:
        self.exit_code = exit_code
        self.captured_argv: list[str] = []
        self.staged_files: dict[str, str] = {}

    def run(self, argv: list[str], *, timeout_seconds: int) -> tuple[int, str, str]:
        self.captured_argv = list(argv)
        # Inspect staged directory mounted via -v <dir>:/work:rw
        v_idx = argv.index("-v")
        host_dir = Path(argv[v_idx + 1].split(":", 1)[0])
        for file_path in sorted(host_dir.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(host_dir).as_posix()
                self.staged_files[rel] = file_path.read_text(encoding="utf-8")
        # Simulate PDF artifact produced by compiler
        if self.exit_code == 0:
            (host_dir / "main.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
        return self.exit_code, f"compiled ok (timeout={timeout_seconds})", ""


def _sample_workspace() -> WorkspaceState:
    return WorkspaceState(
        id="ws_compile",
        owner_id="user_a",
        title="Skripsi Kompilasi",
        citation_style=CitationStyle.APA7,
        files={
            "f1": WorkspaceFile(
                id="f1",
                path="chapters/01_intro.tex",
                format_ext=".tex",
                content=r"\chapter{Intro} Merujuk \cite{santoso2025}.",
            ),
            "f2": WorkspaceFile(
                id="f2",
                path="chapters/02_method.tex",
                format_ext=".tex",
                content=r"\chapter{Method} Detail metodologi.",
            ),
            "f_note": WorkspaceFile(
                id="f_note",
                path="notes/scratch.tex",
                format_ext=".tex",
                content=r"\cite{uncited2025}",
            ),
        },
        timeline=[
            TimelineItem(
                id="t1",
                title="Bab 1",
                position=0,
                linked_file_id="f1",
                kind="manuscript",
                include_in_latex=True,
            ),
            TimelineItem(
                id="t2",
                title="Bab 2",
                position=1,
                linked_file_id="f2",
                kind="manuscript",
                include_in_latex=True,
            ),
            TimelineItem(
                id="t3",
                title="Scratch",
                position=2,
                linked_file_id="f_note",
                kind="notes",
                include_in_latex=False,
            ),
        ],
        library=[
            LibraryItem(
                id="l1",
                source="upload",
                doi=None,
                cite_key="santoso2025",
                title="Studi Utama",
                authors=["Budi Santoso"],
                year=2025,
                venue="Jurnal AI",
            ),
            LibraryItem(
                id="l2",
                source="upload",
                doi=None,
                cite_key="uncited2025",
                title="Referensi Tidak Dikutip",
                authors=["Andi Uncited"],
                year=2025,
                venue="Prosiding",
            ),
        ],
    )


def test_docker_compiler_enforces_hardening_flags_and_partial_includeonly() -> None:
    ws = _sample_workspace()
    runner = _RecordingRunner()
    adapter = DockerSandboxedCompilerAdapter(
        image="thesis-companion/compiler:phase2",
        runner=runner,
    )

    result = adapter.compile(
        ws,
        CompileRequest(
            engine=CompilerEngine.TECTONIC,
            entry_file="main.tex",
            target_item_id="t1",
            timeout_seconds=25,
        ),
    )
    assert result.success is True
    assert result.includeonly_directive == "\\includeonly{chapters/01_intro}"
    assert result.output_filename == "main.pdf"
    assert result.output_bytes_b64 is not None

    # Mandatory Docker sandbox flags MUST all be present
    argv = runner.captured_argv
    assert argv[0] == "docker"
    assert "--network=none" in argv
    assert "--read-only" in argv
    assert "--memory=1g" in argv
    assert "--cpus=1" in argv
    assert "--pids-limit=128" in argv
    assert "--cap-drop=ALL" in argv
    assert "--security-opt=no-new-privileges:true" in argv

    # Staged main.tex includes \includeonly and references.bib is Strict Cited-Only
    assert "\\includeonly{chapters/01_intro}" in runner.staged_files["main.tex"]
    assert "santoso2025" in runner.staged_files["references.bib"]
    assert "uncited2025" not in runner.staged_files["references.bib"]


def test_docker_compiler_rejects_flag_injection_and_path_traversal() -> None:
    ws = _sample_workspace()
    runner = _RecordingRunner()
    adapter = DockerSandboxedCompilerAdapter(runner=runner)

    with pytest.raises(ValidationError, match="must not start with"):
        adapter.compile(ws, CompileRequest(engine=CompilerEngine.TECTONIC, entry_file="-shell-escape"))
    with pytest.raises(ValidationError, match="Unsafe path segment"):
        adapter.compile(ws, CompileRequest(engine=CompilerEngine.TYPST, entry_file="../main.typ"))


def test_zip_export_bundle_is_deterministic_and_strict_cited_only() -> None:
    ws = _sample_workspace()
    z1 = build_manuscript_zip_bundle(ws)
    z2 = build_manuscript_zip_bundle(ws)
    assert z1 == z2  # Bit-for-bit deterministic bundle

    with zipfile.ZipFile(BytesIO(z1), "r") as zf:
        names = zf.namelist()
        assert "main.tex" in names
        assert "references.bib" in names
        assert "manifest.json" in names
        assert "chapters/01_intro.tex" in names
        assert "chapters/02_method.tex" in names
        # Excluded scratch note not bundled or leaked into references.bib
        bib = zf.read("references.bib").decode("utf-8")
        assert "santoso2025" in bib
        assert "uncited2025" not in bib

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["cited_keys"] == ["santoso2025"]
        assert manifest["uncited_keys"] == ["uncited2025"]
        assert all(not n.startswith("/") and ".." not in n for n in names)


def test_compiler_dockerfile_uses_non_root_user() -> None:
    df = Path("docker/compiler/Dockerfile")
    assert df.is_file()
    content = df.read_text(encoding="utf-8")
    assert "USER " in content
    assert "tectonic" in content.lower()
    assert "pandoc" in content.lower()
    assert "typst" in content.lower()
