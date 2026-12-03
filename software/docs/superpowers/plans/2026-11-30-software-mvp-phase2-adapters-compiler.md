# Thesis Companion (`software/`) - MVP Phase 2: Cloud Adapters, PDF Pipeline & Sandboxed Compiler Plan

**Goal:** Build and verify the Phase 2 adapter layer around the Phase 1 deterministic orchestrator - covering persistent multi-tenant SQLite and Supabase RLS repositories, OpenAlex and Zotero Web API v3 literature adapters, PyMuPDF PDF ingestion with deterministic non-DOI fallback, a hardened Docker compiler adapter (Tectonic/XeLaTeX + Typst + Pandoc + smart partial `\includeonly`), and a 1-click `.zip` manuscript exporter with Strict Cited-Only `references.bib`.

**Architecture:** Strictly adheres to the hexagonal ports-and-adapters boundary defined in `ARCHITECTURE.md`.
Every external service sits behind a typed Python `Protocol` with injectable HTTP/subprocess transports so the entire test suite runs 100% deterministically offline inside `run-bwrap.sh`.
Zero LLM reasoning loops exist in `software/`.

## Global Security & Integrity Invariants (Phase 2 Review Focus)

1. **Multi-Tenant RLS Enforcement:** `SQLiteWorkspaceRepository`, `SupabaseWorkspaceRepository`, and `backend/migrations/001_supabase_rls.sql` enforce `(user_id, workspace_id)` isolation on every read, write, approval CAS, checkpoint undo, and `.zip` export without existence oracles.
2. **Secret Hygiene & Runtime Credentials:** Zotero API keys (`X-Zotero-API-Key`) and Supabase bearer JWTs are passed strictly at request/runtime boundaries and never persisted into workspaces, checkpoints, audit logs, or SSE events.
3. **Hostile PDF & Literature Input Hardening:** Uploaded PDFs are checked for `%PDF-` magic header, maximum byte size cap, safe relative filenames, and non-DOI deterministic collision-safe `cite_key` generation (`santoso2025b`).
4. **Sandboxed Compiler Isolation:** `DockerSandboxedCompilerAdapter` invokes Docker strictly via `argv` list (zero shell interpolation) with mandatory hardening flags (`--network=none`, `--read-only`, `--memory=1g`, `--cpus=1`, `--pids-limit=128`, `--cap-drop=ALL`, `--security-opt=no-new-privileges`) and validates all staged file paths.
5. **Policy-Gated Compile & Safe `.zip` Export:** All compile requests route through `CommandBus` (`compiler.run` capability group) so `read_only` denies and `approve_edits` pauses for approval; `.zip` bundles reject Zip Slip paths and strictly emit Cited-Only `references.bib`.

## Phase 2 TDD Tasks

1. **Task 1 - Persistent SQLite Repository & Supabase RLS Adapter + Migration:**
   - `backend/migrations/001_supabase_rls.sql`
   - `backend/app/adapters/sqlite_repository.py` (`SQLiteWorkspaceRepository`)
   - `backend/app/adapters/supabase_repository.py` (`SupabaseConfig`, `SupabaseWorkspaceRepository`)
   - `tests/backend/test_persistence_adapters.py`
2. **Task 2 - Literature & PDF Ingestion Adapters (OpenAlex + Zotero v3 + PyMuPDF):**
   - `backend/app/adapters/literature.py` (`OpenAlexAdapter`, `ZoteroV3Adapter`, `PyMuPdfIngestionAdapter`)
   - `tests/backend/test_literature_and_pdf.py`
3. **Task 3 - Sandboxed Docker Compiler Adapter & 1-Click `.zip` Exporter:**
   - `docker/compiler/Dockerfile`
   - `backend/app/adapters/compiler.py` (`CompilerEngine`, `CompileRequest`, `CompileResult`, `DockerSandboxedCompilerAdapter`)
   - `backend/app/services/zip_export.py` (`build_manuscript_zip_bundle`)
   - `tests/backend/test_compiler_and_zip_export.py`
4. **Task 4 - Phase 2 FastAPI Routes & End-to-End Integration:**
   - Wire `library.add` into `PolicyGate` (`files.write`) and `CommandBus` (auto-normalizing via `normalize_and_deduplicate_library` with checkpoint + audit + `STATE_DELTA`)
   - Expose Phase 2 HTTP routes in `backend/app/api/app.py`:
     - `POST /api/v1/workspaces/{workspace_id}/library/import/openalex`
     - `POST /api/v1/workspaces/{workspace_id}/library/import/zotero`
     - `POST /api/v1/workspaces/{workspace_id}/library/upload-pdf`
     - `POST /api/v1/workspaces/{workspace_id}/compile`
     - `GET /api/v1/workspaces/{workspace_id}/export.zip`
   - `tests/backend/test_phase2_api_e2e.py`
