# Thesis Companion (`software/`) - Architecture Decision Log

Records settled `W2` and `W3` decisions for `thesis-companion/software/`.

## SW-001 - Cloud Multi-Tenant Research IDE with 100% Deterministic Backend Orchestrator

- **Date:** 2026-11-30
- **Status:** ACCEPTED (`W2 Q1-Q27` via `dd71e95e.ht-ml.app` & `9e60c6ac.ht-ml.app`)
- **Decision:** Build `software/` as a 100% deterministic Python FastAPI orchestrator behind typed adapter ports (Supabase RLS, OpenAlex/Zotero/PyMuPDF, Docker LaTeX/Typst compiler, sibling `../agent/`), keeping all LLM reasoning strictly outside `software/`.
- **Rationale:** Eliminates silent state corruption, guarantees repeatable tests offline, and preserves clean separation with sibling `../agent/`.

## SW-002 - Zero-Trust Command Bus (7 Capability Groups x 3 Modes) + Auto-Checkpoint & 1-Click Undo

- **Date:** 2026-11-30
- **Status:** ACCEPTED (`W2 Q1-Q27`)
- **Decision:** Route both human and agent mutations through one typed Command Bus guarded by `strictest(workspace_mode, declared_mode)` across 7 capability groups and 3 modes (`read_only`, `approve_edits` default, `auto_pilot`), with single-use approvals (`409` on replay), immutable pre-mutation checkpoints, audit trail, and atomic 1-click Undo.
- **Rationale:** Prevents privilege escalation, cross-tenant spoofing, and accidental manuscript loss while enabling seamless AI collaboration.

## SW-003 - Strict Cited-Only Auto-Dafpus (APA 7+) and Deterministic Non-DOI Keys

- **Date:** 2026-11-30
- **Status:** ACCEPTED (`W2 Q1-Q27`)
- **Decision:** Generate the bibliography strictly from verified `\cite{}` references present in the manuscript, never leaking uncited library items, and assign collision-safe deterministic citation keys (for example `santoso2025b`) for local non-DOI PDFs.
- **Rationale:** Directly eliminates the "illusion of rigor" and broken `.bib` pain points identified across 10 competitors (`dd71e95e.ht-ml.app`).

## SW-004 - W3 Sign-Off: Full 6-Task Phase 1 Spine, Strict 3-Phase Order, and Isolated Feature Worktree

- **Date:** 2026-11-30
- **Status:** ACCEPTED (`W3` Lavish tracked-batch sign-off: `q1-w3-lock-docs`, `q2-phase1-checkpoint`, `q3-git-worktree-flow`, `q4-ui-preview-timing`)
- **Decision:**
  1. Lock full `W2`/`W3` contracts into `ARCHITECTURE.md` and `DECISION_LOG.md` before writing production code.
  2. Execute the full 6-task TDD Phase 1 vertical spine (Core Deterministic Orchestrator) end-to-end before starting Phase 2 adapters and Phase 3 Research IDE UI.
  3. Create one baseline documentation/env commit on `master` (upon explicit Send & End launch approval), then isolate Phase 1 implementation on `feat/phase1-core-orchestrator` (git worktree/branch, local only without push until explicit approval).
- **Rationale:** Guarantees a rock-solid, 100% test-verified deterministic core before layering external cloud services and frontend surfaces.
