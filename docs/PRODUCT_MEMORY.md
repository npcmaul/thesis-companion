# Thesis Companion — Shared Product Memory

Product-level shared memory across all Thesis Companion subrepos (`software/` and `agent/`).
Every subrepo `AGENTS.md` links here so fresh agent sessions share product context without sharing raw chat transcripts.

## 1. Product Topology (Separate Subrepos — Not One Flat Folder)

| Subrepo | Path | Layer 2 Domain (`--domain`) | Responsibility | Build Order |
| :--- | :--- | :--- | :--- | :--- |
| **Software** | `thesis-companion/software/` | `swe` | Deployment software: reference library, agent-integrated chat, thesis layout optimisation | **1st (Active)** |
| **Agent** | `thesis-companion/agent/` | `agent` | Deep-research agent harness, tool contracts, multi-turn & multi-agent evals | **2nd (After software verified)** |

## 2. Cross-Subrepo Boundaries & Integration Rules

- Each subrepo owns its own `.git`, `.agent-env.json`, `.agent-env/`, `.agents/skills/`, `.verify-gate.json`, and dedicated tmux session (`tc-software`, `tc-agent`).
- Do **not** couple subrepo folder names to domain profile names; `.agent-env.json` declares the domain deterministically.
- Cross-subrepo contracts (API schemas, data formats, tool interfaces) live in product-level `ARCHITECTURE.md` and `DECISION_LOG.md` once agreed in `W2` (`grilling`).

## 3. Active Operating Constraints (Trial-and-Error Phase)

- **Platform Reference Only:** `~/Projects/github/npcmaul/dotfiles` is the platform documentation & ops repo — do not edit `dotfiles` while building Thesis Companion product features unless explicitly asked.
- **No Unauthorized Git Publication:** Never commit, push, or publish without explicit user approval.
- **Workflow Order:** Follow `W2` (`grilling` / `/grill-me`) -> `W3` (architecture plan & git worktree) -> `W4` (TDD + guarded implementation) -> `W5` (`verify_gate.py`) -> `W6` (`codex exec -s read-only`).
- **Host Isolation:** Ignore unmanaged Omarchy desktop symlinks in `~/.agents/skills/`; never mix host OS skills into project environments.
