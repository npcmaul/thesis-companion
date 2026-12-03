from __future__ import annotations

import base64
import re
import subprocess
import tempfile
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.domain.models import WorkspaceState, validate_relative_path
from backend.app.services.auto_dafpus import build_strict_cited_dafpus
from backend.app.services.timeline_latex import render_partial_includeonly, sync_main_tex
from backend.app.services.zip_export import is_reserved_bundle_path, ordered_manuscript_tex_contents

_SAFE_IMAGE_RE = re.compile(r"^[A-Za-z0-9._:/-]+$")
_SAFE_ENTRY_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


class CompilerEngine(StrEnum):
    TECTONIC = "tectonic"
    TYPST = "typst"
    PANDOC_DOCX = "pandoc_docx"
    PANDOC_HTML = "pandoc_html"


_ALLOWED_ENTRY_EXTS: dict[CompilerEngine, tuple[str, ...]] = {
    CompilerEngine.TECTONIC: (".tex",),
    CompilerEngine.TYPST: (".typ",),
    CompilerEngine.PANDOC_DOCX: (".tex", ".md"),
    CompilerEngine.PANDOC_HTML: (".tex", ".md"),
}


def default_entry_file_for(engine: CompilerEngine) -> str:
    if engine == CompilerEngine.TYPST:
        return "main.typ"
    return "main.tex"


class CompileRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    engine: CompilerEngine = CompilerEngine.TECTONIC
    entry_file: str = "main.tex"
    target_item_id: str | None = None
    timeout_seconds: int = Field(default=30, ge=1, le=120)

    @model_validator(mode="after")
    def _validate_entry_file_and_engine(self) -> CompileRequest:
        safe = validate_relative_path(self.entry_file)
        for seg in safe.split("/"):
            if seg.startswith("-") or not _SAFE_ENTRY_SEGMENT_RE.match(seg):
                raise ValueError(f"Unsafe entry_file path segment rejected: {seg!r}.")
        allowed = _ALLOWED_ENTRY_EXTS[self.engine]
        if not safe.lower().endswith(allowed):
            raise ValueError(
                f"Engine {self.engine.value!r} requires entry_file ending with {allowed}."
            )
        if self.target_item_id is not None and self.engine != CompilerEngine.TECTONIC:
            raise ValueError("Partial target_item_id compile is supported only for Tectonic.")
        return self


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


def _decode_stream(raw: str | bytes | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


class SubprocessCommandRunner:
    """Executes argv directly with shell=False, timeout enforcement, and container cleanup."""

    def run(self, argv: list[str], *, timeout_seconds: int) -> tuple[int, str, str]:
        container_name: str | None = None
        if "--name" in argv:
            idx = argv.index("--name")
            if idx + 1 < len(argv):
                container_name = argv[idx + 1]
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
            if container_name is not None:
                subprocess.run(
                    ["docker", "rm", "-f", container_name],
                    shell=False,
                    capture_output=True,
                    check=False,
                    timeout=5,
                )
            return (
                124,
                _decode_stream(exc.stdout),
                f"Compiler timed out after {timeout_seconds}s.",
            )


class CompilerAdapter(Protocol):
    def compile(self, ws: WorkspaceState, req: CompileRequest) -> CompileResult: ...


def _inject_includeonly(main_tex: str, directive: str) -> str:
    if "\\begin{document}" in main_tex:
        idx = main_tex.index("\\begin{document}")
        return f"{main_tex[:idx]}{directive}\n{main_tex[idx:]}"
    return f"{directive}\n{main_tex}"


def _redact_host_staging_paths(argv: list[str], stage_root: Path) -> list[str]:
    root_str = str(stage_root)
    return [arg.replace(root_str, "<sandbox-work>") for arg in argv]


class DockerSandboxedCompilerAdapter:
    """Hardened Docker compiler adapter (network=none, read-only, non-root, argv-only)."""

    def __init__(
        self,
        *,
        image: str = "thesis-companion/compiler:phase2",
        runner: CommandRunner | None = None,
        max_output_bytes: int = 50 * 1024 * 1024,
    ) -> None:
        if not _SAFE_IMAGE_RE.match(image) or image.startswith("-"):
            raise ValueError(f"Unsafe Docker image reference: {image!r}.")
        self._image = image
        self._runner: CommandRunner = runner or SubprocessCommandRunner()
        self._max_output_bytes = max_output_bytes

    def _engine_argv(self, req: CompileRequest) -> tuple[list[str], str]:
        entry_rel = PurePosixPath(req.entry_file)
        if req.engine == CompilerEngine.TECTONIC:
            # Tectonic emits <stem>.pdf next to the input file
            out_path = entry_rel.with_suffix(".pdf").as_posix()
            return (
                [
                    "tectonic",
                    "-X",
                    "compile",
                    "--synctex",
                    "--keep-logs",
                    "--",
                    req.entry_file,
                ],
                out_path,
            )
        if req.engine == CompilerEngine.TYPST:
            out_name = entry_rel.with_suffix(".pdf").as_posix()
            return (["typst", "compile", "--", req.entry_file, out_name], out_name)
        if req.engine == CompilerEngine.PANDOC_DOCX:
            out_name = f"{entry_rel.stem}.docx"
            return (
                [
                    "pandoc",
                    "--bibliography=references.bib",
                    "--citeproc",
                    "-o",
                    out_name,
                    "--",
                    req.entry_file,
                ],
                out_name,
            )
        out_name = f"{entry_rel.stem}.html"
        return (
            [
                "pandoc",
                "--bibliography=references.bib",
                "--citeproc",
                "--standalone",
                "-o",
                out_name,
                "--",
                req.entry_file,
            ],
            out_name,
        )

    def compile(self, ws: WorkspaceState, req: CompileRequest) -> CompileResult:
        synced_ws, _ = sync_main_tex(ws)
        includeonly: str | None = None
        if req.target_item_id is not None:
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
        container_name = f"tc_cmp_{uuid4().hex[:12]}"

        with tempfile.TemporaryDirectory(prefix="tc_compile_") as tmp_dir:
            tmp_parent = Path(tmp_dir).resolve()
            # Keep parent private (0o700) to host user while giving container UID 10001 rw on /work
            tmp_parent.chmod(0o700)
            stage_root = tmp_parent / "work"
            stage_root.mkdir(mode=0o777)
            stage_root.chmod(0o777)

            staged_paths: set[str] = set()
            for file_obj in sorted(synced_ws.files.values(), key=lambda f: f.path):
                if file_obj.id in excluded_file_ids:
                    continue
                rel = validate_relative_path(file_obj.path)
                if is_reserved_bundle_path(rel):
                    continue
                dest = (stage_root / rel).resolve()
                if not dest.is_relative_to(stage_root):
                    raise ValueError(f"Staged file escapes sandbox directory: {rel!r}.")
                if dest.exists() and dest.is_dir():
                    raise ValueError(f"Path conflict between file and directory: {rel!r}.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                content = file_obj.content
                if rel == "main.tex" and includeonly is not None:
                    content = _inject_includeonly(content, includeonly)
                dest.write_text(content, encoding="utf-8")
                staged_paths.add(rel)

            if req.entry_file not in staged_paths:
                raise ValueError(
                    f"Entry file {req.entry_file!r} not found in staged workspace."
                )

            bib_path = stage_root / "references.bib"
            bib_path.write_text(
                dafpus.bibtex + ("\n" if dafpus.bibtex else ""),
                encoding="utf-8",
            )

            argv = [
                "docker",
                "run",
                "--rm",
                "--name",
                container_name,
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

            exit_code, stdout, stderr = self._runner.run(
                argv,
                timeout_seconds=req.timeout_seconds,
            )
            raw_out_path = stage_root / expected_output
            out_path = raw_out_path.resolve()
            output_b64: str | None = None
            output_name: str | None = None
            if (
                exit_code == 0
                and raw_out_path.exists()
                and not raw_out_path.is_symlink()
                and out_path.is_file()
                and out_path.is_relative_to(stage_root)
            ):
                size = out_path.stat().st_size
                if size > self._max_output_bytes:
                    raise ValueError(
                        f"Compiled output artifact exceeds maximum allowed size ({size} bytes)."
                    )
                output_b64 = base64.b64encode(out_path.read_bytes()).decode("ascii")
                output_name = PurePosixPath(expected_output).name

            return CompileResult(
                success=exit_code == 0,
                engine=req.engine,
                exit_code=exit_code,
                command_argv=_redact_host_staging_paths(argv, stage_root),
                stdout=stdout,
                stderr=stderr,
                includeonly_directive=includeonly,
                output_filename=output_name,
                output_bytes_b64=output_b64,
            )
