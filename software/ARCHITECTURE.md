# Thesis Companion (`software/`) - Architecture Blueprint & W3 Contract

This document is the authoritative Layer 3 architecture contract for `thesis-companion/software/` (domain: `swe`), settled across `W2` (`Q1-Q27`) and `W3` final sign-off (`q1-w3-lock-docs` through `q4-ui-preview-timing`).
Read `../AGENTS.md` and `AGENTS.md` for shared product topology and operating constraints.

## 1. Psychological North Star & UX Laws

- **North Star:** A researcher can stay immersed for hours in one calm, warm, cohesive workspace - from exploring literature, reading PDFs and digital books, mapping citation networks, and structuring arguments, to producing a publication-ready scientific manuscript with an automatic standards-compliant bibliography - without context-switching across fragmented tabs, manual formatting friction, or fear of losing control and academic integrity.
- **UX Law:** Calm Surface, Deep Engine (iOS-grade progressive disclosure over IDE-level capability).
- **Orchestrator Law:** `software/` is 100% deterministic with zero LLM loops inside this subrepo; all AI research calls cross typed adapter boundaries to sibling `../agent/` (deterministic Mock Agent in Phase 1).
- **Citation Integrity Law:** Strict Cited-Only Auto-Dafpus (APA 7+ default) - uncited library items never leak into the generated bibliography, and non-DOI local PDFs receive deterministic collision-safe keys (for example `santoso2025b`).

## 2. System Topology (Typed Adapter Architecture)

1. **Frontend Research IDE (`Phase 3`):** React + TypeScript (Vite) + Dockview collapsible panes, CodeMirror 6 + PDF.js (signature highlight-to-cite bridge), Cytoscape citation graph, Muse Animated Companion (5 states x 3 characters), `Cmd+K` command palette, and frontend `PermissionContext` mirroring backend policy.
2. **Backend Deterministic Orchestrator (`Phase 1` - Active W4):** Python + FastAPI exposing REST command endpoints and an AG-UI Server-Sent Events (SSE) real-time stream (`RFC 6902 STATE_DELTA` and `COMPANION_STATE`).
3. **Typed Adapter Ports (`Phase 2`):**
   - **Persistence & Multi-Tenancy:** Supabase adapter (Auth RLS, Postgres, File Storage) isolated by `(user_id, workspace_id)`; in-memory/SQLite test adapter in Phase 1.
   - **Literature & PDF Pipeline:** OpenAlex API + optional Zotero Web API v3 + PyMuPDF parser (upgradeable to Docling/GROBID) with deterministic non-DOI fallback.
   - **Sandboxed Compiler:** Docker compiler container (Tectonic/TeX Live + Pandoc + Typst + SyncTeX) supporting smart partial chapter compile (`\includeonly`) and 1-click `.zip` export.
   - **Sibling Deep-Research Harness:** `../agent/` (domain `agent`, built second); Phase 1 integrates via a deterministic Mock Agent implementing the same typed command envelope.

## 3. Zero-Trust Command Bus & 7x3 Permission Matrix

Both human users and agents submit mutations through the same typed `CommandEnvelope` (`actor`, `user_id`, `workspace_id`, `declared_mode`, `capability_group`, `command`, `payload`, `rationale`).
Every command traverses five deterministic stages:

1. **Command Envelope Validation:** Validate tenant ownership `(user_id, workspace_id)`, reject path traversal (`../`, absolute paths, null bytes), and reject duplicate timeline IDs.
2. **Policy Gate (`7 Capability Groups x 3 Modes`):** Always evaluate `strictest(workspace_mode, envelope.declared_mode)` and check capability membership:
   - `workspace.read`, `library.read`: `ALLOW` in `read_only`, `approve_edits`, and `auto_pilot`.
   - `files.write`, `timeline.write`: `DENY` in `read_only`; `APPROVAL + DIFF` in `approve_edits` (default); `ALLOW + CHECKPOINT` in `auto_pilot`.
   - `ui.theme_settings`, `compiler.run`: `DENY` in `read_only`; `APPROVAL` in `approve_edits`; `ALLOW` in `auto_pilot`.
   - `workspace.delete`: `DENY` in `read_only`; `APPROVAL + CHECKPOINT` in `approve_edits`; `EXPLICIT_CONFIRM` in `auto_pilot`.
3. **Immutable Auto-Checkpoint & Audit Log:** Snapshot pre-mutation workspace state and write an immutable audit entry before mutating state; single-use approval tokens return `409 Conflict` on replay.
4. **Atomic Mutation & Sync:** Apply workspace mutation, synchronize Vertical Timeline <-> LaTeX `\include{}` order, and recompute Strict Cited-Only Auto-Dafpus.
5. **Live UI Sync (AG-UI SSE):** Broadcast `RFC 6902 STATE_DELTA` and `COMPANION_STATE` events to subscribed workspace streams.

## 4. Top 5 Security & Integrity Invariants (Mandatory Regression Tests)

1. **Cross-Tenant Spoofing:** Every repo and API operation validates `(user_id, workspace_id)` and rejects mismatches with `403`.
2. **Privilege Escalation:** Policy Gate always enforces `strictest(workspace_mode, declared_mode)` and validates capability membership.
3. **Path Traversal & Timeline Integrity:** Reject `../`, absolute paths, null bytes, and duplicate IDs on timeline reorder.
4. **Non-DOI Keys & Uncited Isolation:** Local non-DOI PDFs receive deterministic disambiguated keys (`santoso2025b`), and uncited items never appear in Auto-Dafpus.
5. **Single-Use Approvals & Atomic Undo:** Replaying a consumed approval fails with `409`; 1-click Undo atomically restores the workspace-bound pre-state snapshot.

## 5. Phased Vertical Delivery Roadmap (Strict 3-Phase Order)

- **Phase 1 - Core Deterministic Orchestrator (`W4` Active, 6 TDD Tasks):**
  1. **Task 1:** Typed domain models (`CommandEnvelope`, `PermissionMode`, `CapabilityGroup`, `Workspace`, `TimelineBlock`, `LibraryEntry`, `AuditEvent`, `Checkpoint`) and path/ID validators.
  2. **Task 2:** Zero-Trust Policy Gate (`7x3` matrix, `strictest(workspace_mode, declared_mode)`, single-use approval registry with `409` replay protection).
  3. **Task 3:** Multi-tenant repository (`403` cross-tenant enforcement), Command Bus, immutable Auto-Checkpoint, Audit Trail, and atomic 1-Click Undo.
  4. **Task 4:** Vertical Timeline <-> LaTeX `\include{}` deterministic bidirectional sync + partial `\includeonly` generator.
  5. **Task 5:** Strict Cited-Only Auto-Dafpus Engine (APA 7+ sorting, `\cite{}` extraction, deterministic non-DOI key disambiguation, zero uncited leaks).
  6. **Task 6:** AG-UI SSE Event Hub (`RFC 6902 STATE_DELTA`, `COMPANION_STATE`), FastAPI HTTP/SSE API, and Deterministic Mock Agent end-to-end integration tests.
- **Phase 2 - Cloud Adapters, PDF Pipeline & Sandboxed Docker Compiler:** Supabase Auth/Postgres/Storage RLS adapter, OpenAlex + Zotero v3 adapters, PyMuPDF parser, and Tectonic/TeX Live + Pandoc + Typst compiler container with 1-click `.zip` export.
- **Phase 3 - iOS-Sleek Research IDE Frontend & Cloud Deploy:** React + TS (Vite) + Dockview IDE, frontend `PermissionContext`, Cytoscape citation graph, CodeMirror 6 + PDF.js highlight-to-cite bridge, Muse Animated Companion, `Cmd+K`, deployed to Vercel + Fly.io/Railway.
