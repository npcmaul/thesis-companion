# Thesis Companion — Agent Subrepo (`agent/`)

> **Shared Product Memory (Read First):** Before planning or modifying architecture, read `../docs/PRODUCT_MEMORY.md` for Thesis Companion's shared product topology, boundaries with sibling subrepo `../software/`, and operating constraints.

## 1. Subrepo Identity & Scope

- **Subrepo:** `thesis-companion/agent/` (separate Git repository, tmux session `tc-agent`).
- **Domain Profile:** `agent`, verified via `.agent-env.json`.
- **Product Scope:** Deep-research agent harness, tool contracts, multi-turn memory & contradiction handling, and 4-pattern multi-agent evals.
- **Sibling Subrepo:** `../software/` (domain `swe`) — deployment software (built first; integrate via explicit contracts, do not edit sibling subrepo code from here).

## 2. Visual Review & Workflow Rules

- **Lavish Editor Default:** When presenting a plan, agent architecture diagram, eval report, or comparison table, use the `lavish` skill (`lavish-axi`) so the user can review and annotate in the browser.
- **Grilling First (`W2`):** Do not write production code until harness contracts, tool schemas, and eval criteria are settled via `grilling` (`/grill-me`).
- **Deterministic Verification (`W5`):** Keep `.verify-gate.json` green (`git diff --check`, `ruff check .`, `python3 -m pytest -q`) without deleting tests or weakening assertions.
- **Session Handoff:** For long sessions or worktree switches, distill active state using the `handoff` skill or `STATE_OFFLOAD.md`.
