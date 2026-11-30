from __future__ import annotations

import base64
import re
import subprocess
import tempfile
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.domain.models import WorkspaceState, validate_relative_path
from backend.app.services.auto_dafpus import build_strict_cited_dafpus
from backend.app.services.timeline_latex import render_partial_includeonly, sync_main_tex
from backend.app.services.zip_export import ordered_manuscript_tex_contents

_SAFE_IMAGE_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")


class CompilerEngine(StrEnum):
    TECTONIC = "tectonic"
    TYPST = "typst"
    PANDOC_DOCX = "pandoc_docx"
    PANDOC_HTML = "pandoc_html"


class CompileRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    engine: CompilerEngine = CompilerEngine.TECTONIC
    entry_file: str = "main.tex"
    target_item_id: str | None = None
    timeout_seconds: int = Field(default=30, ge=1, le=120)

    @field_validator("entry_file")
    @classmethod
    def _validate_entry_file(cls, value: str) -> str:
        safe = validate_relative_path(value)
        if safe.startswith("-"):
            raise ValueError("entry_file must not start with '-'.")
        return safe


class CompileResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    success: bool
    engine: CompilerEngine
    exit_code: int
    command_argv: list[str]
    stdout: str
    stderr: str
    includeonly_directive: str | None = None
    output_filename: str | None = None
    output_bytes_b64: str | None = None


class CommandRunner(Protocol):
    def run(self, argv: list[str], *, timeout_seconds: int) -> tuple[int, str, str]: ...


class SubprocessCommandRunner:
    """Executes argv directly with shell=False and strict timeout enforcement."""

    def run(self, argv: list[str], *, timeout_seconds: int) -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                argv,
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
            return proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as exc:
            return 124, str(exc.stdout or ""), f"Compiler timed out after {timeout_seconds}s."


class CompilerAdapter(Protocol):
    def compile(self, ws: WorkspaceState, req: CompileRequest) -> CompileResult: ...


def _inject_includeonly(main_tex: str, directive: str) -> str:
    if "\\begin{document}" in main_tex:
        idx = main_tex.index("\\begin{document}")
        return f"{main_tex[:idx]}{directive}\n{main_tex[idx:]}"
    return f"{directive}\n{main_tex}"


class DockerSandboxedCompilerAdapter:
    """Hardened Docker compiler adapter (network=none, read-only, non-root, argv-only)."""

    def __init__(
        self,
        *,
        image: str = "thesis-companion/compiler:phase2",
        runner: CommandRunner | None = None,
    ) -> None:
        if not _SAFE_IMAGE_RE.match(image) or image.startswith("-"):
            raise ValueError(f"Unsafe Docker image reference: {image!r}.")
        self._image = image
        self._runner: CommandRunner = runner or SubprocessCommandRunner()

    def _engine_argv(self, req: CompileRequest) -> tuple[list[str], str]:
        stem = PurePosixPath(req.entry_file).stem
        if req.engine == CompilerEngine.TECTONIC:
            return (
                [
                    "tectonic",
                    "-X",
                    "compile",
                    "--synctex",
                    "--keep-logs",
                    req.entry_file,
                ],
                f"{stem}.pdf",
            )
        if req.engine == CompilerEngine.TYPST:
            out_name = f"{stem}.pdf"
            return (["typst", "compile", req.entry_file, out_name], out_name)
        if req.engine == CompilerEngine.PANDOC_DOCX:
            out_name = f"{stem}.docx"
            return (
                [
                    "pandoc",
                    req.entry_file,
                    "--bibliography=references.bib",
                    "--citeproc",
                    "-o",
                    out_name,
                ],
                out_name,
            )
        out_name = f"{stem}.html"
        return (
            [
                "pandoc",
                req.entry_file,
                "--bibliography=references.bib",
                "--citeproc",
                "--standalone",
                "-o",
                out_name,
            ],
            out_name,
        )

    def compile(self, ws: WorkspaceState, req: CompileRequest) -> CompileResult:
        synced_ws, _ = sync_main_tex(ws)
        includeonly: str | None = None
        if req.target_item_id is not None:
            if req.engine != CompilerEngine.TECTONIC:
                raise ValueError("Partial target_item_id compile is supported only for Tectonic.")
            includeonly = render_partial_includeonly(
                req.target_item_id,
                synced_ws.timeline,
                synced_ws.files,
            )

        tex_contents = ordered_manuscript_tex_contents(synced_ws)
        dafpus = build_strict_cited_dafpus(
            synced_ws.library,
            tex_contents,
            style=synced_ws.citation_style,
        )

        excluded_file_ids = {
            item.linked_file_id
            for item in synced_ws.timeline
            if item.linked_file_id is not None and not item.include_in_latex
        }

        engine_cmd, expected_output = self._engine_argv(req)

        with tempfile.TemporaryDirectory(prefix="tc_compile_") as tmp_dir:
            stage_root = Path(tmp_dir).resolve()
            for file_obj in synced_ws.files.values():
                if file_obj.id in excluded_file_ids:
                    continue
                rel = validate_relative_path(file_obj.path)
                dest = (stage_root / rel).resolve()
                if not dest.is_relative_to(stage_root):
                    raise ValueError(f"Staged file escapes sandbox directory: {rel!r}.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                content = file_obj.content
                if rel == "main.tex" and includeonly is not None:
                    content = _inject_includeonly(content, includeonly)
                dest.write_text(content, encoding="utf-8")

            bib_path = stage_root / "references.bib"
            bib_path.write_text(
                dafpus.bibtex + ("\n" if dafpus.bibtex else ""),
                encoding="utf-8",
            )

            argv = [
                "docker",
                "run",
                "--rm",
                "--network=none",
                "--read-only",
                "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
                "--memory=1g",
                "--cpus=1",
                "--pids-limit=128",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges:true",
                "--user=10001:10001",
                "-v",
                f"{stage_root}:/work:rw",
                "-w",
                "/work",
                self._image,
                *engine_cmd,
            ]

            exit_code, stdout, stderr = self._runner.run(argv, timeout_seconds=req.timeout_seconds)
            out_path = (stage_root / expected_output).resolve()
            output_b64: str | None = None
            output_name: str | None = None
            if exit_code == 0 and out_path.is_file() and out_path.is_relative_to(stage_root):
                output_b64 = base64.b64encode(out_path.read_bytes()).decode("ascii")
                output_name = expected_output

            return CompileResult(
                success=exit_code == 0,
                engine=req.engine,
                exit_code=exit_code,
                command_argv=argv,
                stdout=stdout,
                stderr=stderr,
                includeonly_directive=includeonly,
                output_filename=output_name,
                output_bytes_b64=output_b64,
            )
