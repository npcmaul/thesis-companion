# Thesis Companion — Software Subrepo (`software/`)

> **Shared Product Memory (Read First):** Before planning or modifying architecture, read `../docs/PRODUCT_MEMORY.md` for Thesis Companion's shared product topology, boundaries with sibling subrepo `../agent/`, and operating constraints.

## 1. Subrepo Identity & Scope

- **Subrepo:** `thesis-companion/software/` (separate Git repository, tmux session `tc-software`).
- **Domain Profile:** `swe`, verified via `.agent-env.json`.
- **Product Scope:** Deployment software — reference library, agent-integrated chat UI/integration, and thesis layout optimisation.
- **Sibling Subrepo:** `../agent/` (domain `agent`) — deep-research agent harness (out of scope for direct code edits here; integrate via explicit contracts).

## 2. Visual Review & Workflow Rules

- **Lavish Editor Default:** When presenting a plan, architecture diagram, comparison table, code diff review, or report, use the `lavish` skill (`lavish-axi`) so the user can review and annotate in the browser.
- **Grilling First (`W2`):** Do not write production code until requirements, architecture, and MVP scope are settled via `grilling` (`/grill-me`).
- **Deterministic Verification (`W5`):** Keep `.verify-gate.json` green (`git diff --check`, `ruff check .`, `python3 -m pytest -q`) without deleting tests or weakening assertions.
- **Session Handoff:** For long sessions or worktree switches, distill active state using the `handoff` skill or `STATE_OFFLOAD.md`.
