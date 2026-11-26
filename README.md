# Thesis Companion

**An autonomous research-library agent that turns academic discovery into
a traceable, evidence-bounded reading workflow.**

Thesis Companion is designed to discover academic literature, validate
bibliographic metadata, identify duplicates, retrieve legally accessible
research content, create evidence-grounded annotations, and maintain a
persistent research library.

The system is intended to operate unattended within explicit resource,
time, permission, and safety boundaries.

## Project status

Pre-kickoff planning. Implementation is not yet authorized.

## Product direction

The initial product is an Autonomous Research Library Agent:

1. Receive a scheduled or manual research trigger.
2. Discover papers from a selected academic metadata provider.
3. Normalize and validate bibliographic metadata.
4. Detect exact DOI duplicates and flag uncertain matches.
5. Retrieve legally accessible full text where permitted.
6. Create evidence-bounded notes with source locators.
7. Store papers, notes, and provenance in a persistent library.
8. Produce a reading brief and an execution report.

Abstract-only analysis must be explicitly labeled `ABSTRACT_ONLY`.
The agent must never claim to have analyzed full text when it has not.

## Core engineering principles

- Evidence before claims.
- Explicit state over implicit agent memory.
- Deterministic workflow control wherever practical.
- Bounded retries and resource consumption.
- Safe handling of untrusted academic content.
- Auditable actions and honest partial-failure reporting.
- Human approval for consequential operations.
- One controlled writer at a time during initial development.

## Documentation

- `AGENTS.md` — project-specific agent contract.
- `docs/PROJECT_CHARTER.md` — product scope and boundaries.
- `docs/ARCHITECTURE.md` — proposed system architecture.
- `docs/AGENT_ORCHESTRATION_SPEC.md` — external development orchestration.
- `docs/RESEARCH_PROTOCOL.md` — research discovery and evidence rules.
- `docs/EVIDENCE_SCHEMA.md` — evidence and annotation requirements.
- `docs/TASK_LEDGER.md` — implementation work tracking.
- `docs/DECISION_LOG.md` — architecture and product decisions.
- `docs/RISK_REGISTER.md` — risks and mitigations.
- `docs/COMPETITION_RUNBOOK.md` — competition execution plan.
- `docs/PRE_KICKOFF_CHECKLIST.md` — kickoff readiness.

## Non-goals for the initial release

- Full systematic-review automation.
- Autonomous access to paywalled content.
- Unrestricted browsing or arbitrary shell execution.
- Automatic deletion of uncertain duplicate records.
- Complex multi-agent orchestration inside the product.
- Kubernetes or distributed infrastructure without demonstrated need.
- A feature-rich dashboard before the core workflow is reliable.

## License

MIT. See `LICENSE`.
