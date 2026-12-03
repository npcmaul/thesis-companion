# Thesis Companion (`software/`) — MVP Phase 1: Core Deterministic Orchestrator & Contracts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify the deterministic Python/FastAPI core of `software/` — covering the 7-group × 3-mode Policy Gate, Unified Command Bus, Auto-Checkpoint & 1-Click Undo, Vertical Timeline ↔ LaTeX `\input{}` sync, Strict `Cited-Only` Auto-Dafpus Engine, AG-UI SSE Event Stream, and Deterministic Mock Agent — as an independently testable foundation before Phase 2 (OpenAlex/Zotero/PDF/Docker Compiler) and Phase 3 (React/Vite iOS-Sleek Research IDE).

**Architecture:** Hexagonal (ports-and-adapters) Python package under `backend/app/` with zero LLM loops. All human and agent mutations enter through one typed `CommandBus`, pass through `PolicyGate`, snapshot immutable checkpoints via `WorkspaceRepository`, emit RFC 6902 `STATE_DELTA` + `COMPANION_STATE` events on `EventHub`, and log every decision to `permission_audit_logs`.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic v2, `pytest`, `ruff`, `mypy`, `httpx` (TestClient).

**Spec:** [`ARCHITECTURE.md`](file:///home/maul/Projects/github/npcmaul/thesis-companion/software/ARCHITECTURE.md) and [`DECISION_LOG.md`](file:///home/maul/Projects/github/npcmaul/thesis-companion/software/DECISION_LOG.md)

## Global Constraints

- Zero LLM reasoning loops or third-party AI SDK calls inside `software/` (strict separation from sibling `../agent/`).
- Every repository verify gate command in `.verify-gate.json` (`git diff --check`, `ruff check .`, `python3 -m pytest -q`) must pass after every task without skipping or weakening tests.
- Every mutating command maps to exactly one of the 7 Capability Groups (`workspace.read`, `library.read`, `files.write`, `timeline.write`, `ui.theme_settings`, `compiler.run`, `workspace.delete`) and enforces 3 Permission Modes (`read_only`, `approve_edits`, `auto_pilot`).
- `workspace.delete` ALWAYS returns `PENDING_APPROVAL` (even under `auto_pilot`) unless `explicit_delete_confirmed=True` is passed by human approval, and always writes a pre-delete checkpoint.
- Auto-Dafpus uses **Strict `Cited-Only` (Mode Submit)** exclusively: all uploaded/library items are normalized and deduplicated in the canonical bibliography, while the final-page Daftar Pustaka prints and sorts strictly entries cited via `\cite{}` (default APA 7th; supports `apa7`, `ieee`, `chicago`, `harvard`, `custom_csl`).
- Multi-tenant isolation: every repository call requires `(tenant_user_id, workspace_id)` and rejects cross-tenant access deterministically.
- Never commit secrets, `.env`, or bypass sandbox/guards; no git push without explicit user approval.

## Review Focus

1. **Cross-tenant workspace spoofing:** A valid JWT/user ID attempting to read, mutate, approve, or undo a `workspace_id` owned by another user must fail with `TenantAccessError` (`403`) without leaking existence or mutating state — pinned in Task 3.
2. **Privilege escalation via mismatched `declared_groups`:** An agent declaring `declared_mode="auto_pilot"` while the workspace's active policy is `read_only`, or issuing a `files.write` command while `declared_groups` only includes `["workspace.read"]`, must be `DENIED` and recorded in `permission_audit_logs` — pinned in Task 2.
3. **Path traversal & unsafe file paths in `fs.*` commands:** Payloads containing `../`, leading `/`, null bytes, or duplicate timeline IDs must be rejected before hitting storage or generating LaTeX `\input{}` directives — pinned in Task 3 & Task 4.
4. **Malformed or duplicate bibliography records & non-DOI local PDFs:** Two uploaded Indonesian/local PDFs lacking DOIs with identical author+year or broken casing must receive deterministic unique `cite_key` suffixes (`santoso2025`, `santoso2025b`), clean metadata, and never emit uncited items into the final-page Daftar Pustaka — pinned in Task 5.
5. **Stale/double approval replay & undo atomicity:** Approving an already-resolved `approval_id` or rolling back a `checkpoint_id` from another workspace must fail cleanly without corrupting current files or timeline order — pinned in Task 3 & Task 6.

---

## Multi-Phase MVP Roadmap (Scope Decomposition)

- **Phase 1 (This Plan — `docs/superpowers/plans/2026-11-30-software-mvp-phase1-core-orchestrator.md`):** Deterministic Domain Core, Policy Gate, Command Bus, Checkpoints/Undo, Timeline ↔ LaTeX `\input{}` Sync, Strict `Cited-Only` Auto-Dafpus Engine, FastAPI + AG-UI SSE Hub, Deterministic Mock Agent.
- **Phase 2 (Follow-up Plan after Phase 1 verified):** Cloud Adapters — Supabase Auth/Postgres/Storage RLS adapter, OpenAlex + Zotero Web API v3 adapters, `PyMuPDF` PDF ingestion adapter (with non-DOI local fallback), Sandboxed Docker Compiler (`Tectonic`/`TeX Live` + `Pandoc` + `Typst` + smart partial `\includeonly` + 1-click `.zip` export).
- **Phase 3 (Follow-up Plan after Phase 2 verified):** iOS-Sleek Research IDE Frontend (`frontend/` React + TypeScript + Vite + Tailwind + Dockview collapsible panes, absolute Frontend `PermissionContext`, Library/Polyglot Explorer, Cytoscape Citation Graph, Vertical Timeline + CodeMirror 6 + PDF.js signature highlight→cite bridge, Muse-style Animated Companion with 5 live states & 3 swappable vector characters, `⌘K` Palette, Vercel + Docker Compose deployment).

---

## File Structure (Phase 1)

- `backend/pyproject.toml` — package metadata, dependencies (`fastapi`, `pydantic`, `httpx`), ruff/mypy/pytest config.
- `backend/app/domain/models.py` — immutable Pydantic v2 schemas: `PermissionMode`, `CapabilityGroup`, `Actor`, `CompanionState`, `CitationStyle`, `Workspace`, `WorkspaceFile`, `TimelineItem`, `LibraryItem`, `Checkpoint`, `AuditEntry`, `CommandEnvelope`, `CommandResult`, `AgUiEvent`.
- `backend/app/domain/policy.py` — deterministic `COMMAND_CAPABILITY_MAP` and `PolicyGate.evaluate(...)`.
- `backend/app/adapters/repository.py` — `WorkspaceRepository` Protocol + `InMemoryWorkspaceRepository` (strict tenant isolation + atomic snapshot restore).
- `backend/app/services/command_bus.py` — `CommandBus` executing human/agent commands, managing `PENDING_APPROVAL` queue, auto-checkpoints, 1-click undo, audit logging, and emitting RFC 6902 `STATE_DELTA` events.
- `backend/app/services/timeline_latex.py` — deterministic `generate_main_tex_inputs(...)` and path sanitizer keeping Vertical Timeline order synced with modular LaTeX `\input{}` and `\includeonly{}` partial compile targets.
- `backend/app/services/auto_dafpus.py` — deterministic Strict `Cited-Only` bibliography cleaner, deduplicator, `cite_key` generator, `.bib` serializer, and cited-vs-uncited analyzer (`apa7`, `ieee`, `chicago`, `harvard`, `custom_csl`).
- `backend/app/services/event_hub.py` — per-workspace async pub/sub hub producing `STATE_SNAPSHOT`, `STATE_DELTA`, `COMPANION_STATE`, and `APPROVAL_*` AG-UI SSE frames.
- `backend/app/adapters/mock_agent.py` — `AgentRuntimeAdapter` Protocol + `DeterministicMockAgent` driving scripted multi-step companion scenarios through `CommandBus` + `EventHub`.
- `backend/app/api/app.py` — FastAPI application factory exposing workspace CRUD, command execution, approval resolve, checkpoint undo, Auto-Dafpus preview, Mock Agent trigger, and AG-UI SSE stream.
- `tests/backend/` — focused unit & integration tests verifying every task and all 5 Review Focus items.

---

### Task 1: Domain Schemas & Package Scaffold

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/app/__init__.py`
- Create: `backend/app/domain/__init__.py`
- Create: `backend/app/domain/models.py`
- Test: `tests/backend/test_domain_models.py`

**Interfaces:**
- Produces:
  - `PermissionMode` (`"read_only" | "approve_edits" | "auto_pilot"`)
  - `CapabilityGroup` (`"workspace.read" | "library.read" | "files.write" | "timeline.write" | "ui.theme_settings" | "compiler.run" | "workspace.delete"`)
  - `CompanionState` (`"idle" | "thinking" | "executing" | "waiting_approval" | "done"`)
  - `CitationStyle` (`"apa7" | "ieee" | "chicago" | "harvard" | "custom_csl"`)
  - `CommandEnvelope`, `CommandDecision` (`"executed" | "pending_approval" | "denied"`), `CommandResult`, `WorkspaceState`, `WorkspaceFile`, `TimelineItem`, `LibraryItem`, `Checkpoint`, `AuditEntry`, `AgUiEvent`

- [ ] **Step 1: Write the failing test**

```python
# tests/backend/test_domain_models.py
from backend.app.domain.models import (
    CapabilityGroup,
    CitationStyle,
    CommandEnvelope,
    CompanionState,
    PermissionMode,
)


def test_capability_groups_and_defaults():
    assert len(list(CapabilityGroup)) == 7
    assert {m.value for m in PermissionMode} == {"read_only", "approve_edits", "auto_pilot"}
    assert {s.value for s in CompanionState} == {
        "idle", "thinking", "executing", "waiting_approval", "done"
    }
    assert CitationStyle.APA7.value == "apa7"

    env = CommandEnvelope(
        command_id="cmd_1",
        workspace_id="ws_1",
        actor="agent",
        session_id="sess_1",
        declared_mode=PermissionMode.READ_ONLY,
        declared_groups=[CapabilityGroup.WORKSPACE_READ],
        command="fs.list",
        payload={},
        rationale="Inspect workspace tree",
    )
    assert env.actor == "agent"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/backend/test_domain_models.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'backend'`

- [ ] **Step 3: Create `backend/pyproject.toml` and `backend/app/domain/models.py`**

Define all enums and frozen/typed Pydantic v2 models listed in Interfaces, with `WorkspaceState.citation_style` defaulting to `CitationStyle.APA7`, `active_theme` defaulting to `"obsidian-dark-warm"`, `companion_character` defaulting to `"muse-nova"`, and `permission_mode` defaulting to `PermissionMode.APPROVE_EDITS`.

- [ ] **Step 4: Run test & lint to verify pass**

Run: `ruff check . && python3 -m pytest tests/backend/test_domain_models.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/pyproject.toml backend/app/__init__.py backend/app/domain/ tests/backend/test_domain_models.py
git commit -m "feat(domain): add core research IDE and policy gate schemas"
```

---

### Task 2: Deterministic 7-Group × 3-Mode Policy Gate

**Files:**
- Create: `backend/app/domain/policy.py`
- Test: `tests/backend/test_policy_gate.py`

**Interfaces:**
- Consumes: `PermissionMode`, `CapabilityGroup`, `CommandEnvelope` from `backend.app.domain.models`
- Produces:
  - `COMMAND_CAPABILITY_MAP: dict[str, CapabilityGroup]`
  - `PolicyVerdict(decision: Literal["allow", "require_approval", "deny"], capability_group: CapabilityGroup | None, reason: str)`
  - `PolicyGate.evaluate(envelope: CommandEnvelope, workspace_mode: PermissionMode, *, explicit_delete_confirmed: bool = False) -> PolicyVerdict`

- [ ] **Step 1: Write the failing tests (including Review Focus #2)**

```python
# tests/backend/test_policy_gate.py
from backend.app.domain.models import CapabilityGroup, CommandEnvelope, PermissionMode
from backend.app.domain.policy import PolicyGate


def _env(command: str, mode: PermissionMode, groups: list[CapabilityGroup], actor: str = "agent"):
    return CommandEnvelope(
        command_id="cmd_1",
        workspace_id="ws_1",
        actor=actor,
        session_id="sess_1",
        declared_mode=mode,
        declared_groups=groups,
        command=command,
        payload={},
        rationale="test",
    )


def test_read_only_denies_all_writes_and_escalated_declared_mode():
    gate = PolicyGate()
    # Agent claims auto_pilot, but workspace is locked to read_only -> MUST DENY
    verdict = gate.evaluate(
        _env("files.edit", PermissionMode.AUTO_PILOT, [CapabilityGroup.FILES_WRITE]),
        workspace_mode=PermissionMode.READ_ONLY,
    )
    assert verdict.decision == "deny"


def test_undeclared_capability_group_is_denied():
    gate = PolicyGate()
    verdict = gate.evaluate(
        _env("files.edit", PermissionMode.AUTO_PILOT, [CapabilityGroup.WORKSPACE_READ]),
        workspace_mode=PermissionMode.AUTO_PILOT,
    )
    assert verdict.decision == "deny"


def test_approve_edits_pauses_writes_and_allows_reads():
    gate = PolicyGate()
    assert gate.evaluate(
        _env("fs.list", PermissionMode.APPROVE_EDITS, [CapabilityGroup.WORKSPACE_READ]),
        workspace_mode=PermissionMode.APPROVE_EDITS,
    ).decision == "allow"
    assert gate.evaluate(
        _env("timeline.reorder", PermissionMode.APPROVE_EDITS, [CapabilityGroup.TIMELINE_WRITE]),
        workspace_mode=PermissionMode.APPROVE_EDITS,
    ).decision == "require_approval"


def test_delete_requires_approval_even_in_auto_pilot():
    gate = PolicyGate()
    verdict = gate.evaluate(
        _env("fs.delete", PermissionMode.AUTO_PILOT, [CapabilityGroup.WORKSPACE_DELETE]),
        workspace_mode=PermissionMode.AUTO_PILOT,
    )
    assert verdict.decision == "require_approval"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/backend/test_policy_gate.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `PolicyGate` and `COMMAND_CAPABILITY_MAP` in `backend/app/domain/policy.py`**

Map all supported commands (`fs.list`, `fs.read`, `timeline.list`, `compiler.logs`, `library.search`, `graph.query`, `pdf.read_page`, `fs.create`, `files.edit`, `fs.rename`, `bib.normalize`, `timeline.add`, `timeline.rename`, `timeline.reorder`, `theme.set`, `companion.set_character`, `ui.layout`, `compiler.build_partial`, `compiler.build_full`, `fs.delete`, `timeline.remove`, `library.remove`). Enforce `effective_mode = strictest(workspace_mode, envelope.declared_mode)`, verify unknown commands fail closed (`deny`), verify required group is in `envelope.declared_groups`, and enforce `workspace.delete` requiring explicit confirmation even in `auto_pilot`.

- [ ] **Step 4: Run test & lint to verify pass**

Run: `ruff check . && python3 -m pytest tests/backend/test_policy_gate.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/domain/policy.py tests/backend/test_policy_gate.py
git commit -m "feat(policy): implement deterministic 7-group x 3-mode policy gate"
```

---

### Task 3: Multi-Tenant Repository Port, Command Bus, Checkpoints & 1-Click Undo

**Files:**
- Create: `backend/app/adapters/__init__.py`
- Create: `backend/app/adapters/repository.py`
- Create: `backend/app/services/__init__.py`
- Create: `backend/app/services/command_bus.py`
- Test: `tests/backend/test_command_bus.py`

**Interfaces:**
- Consumes: `backend.app.domain.models`, `backend.app.domain.policy.PolicyGate`
- Produces:
  - `TenantAccessError(PermissionError)`, `InvalidPathError(ValueError)`, `ApprovalStateError(ValueError)`
  - `WorkspaceRepository` Protocol + `InMemoryWorkspaceRepository`
  - `CommandBus.execute(user_id: str, envelope: CommandEnvelope) -> CommandResult`
  - `CommandBus.resolve_approval(user_id: str, workspace_id: str, approval_id: str, *, approve: bool) -> CommandResult`
  - `CommandBus.undo_checkpoint(user_id: str, workspace_id: str, checkpoint_id: str) -> WorkspaceState`

- [ ] **Step 1: Write the failing tests (including Review Focus #1, #3, #5)**

```python
# tests/backend/test_command_bus.py
import pytest
from backend.app.adapters.repository import InMemoryWorkspaceRepository, TenantAccessError
from backend.app.domain.models import CapabilityGroup, CommandEnvelope, PermissionMode
from backend.app.services.command_bus import ApprovalStateError, CommandBus, InvalidPathError


def test_cross_tenant_command_is_blocked():
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(owner_id="user_a", title="Tesis A")
    bus = CommandBus(repo=repo)
    env = CommandEnvelope(
        command_id="c1", workspace_id=ws.id, actor="human", session_id="s1",
        declared_mode=PermissionMode.AUTO_PILOT,
        declared_groups=[CapabilityGroup.FILES_WRITE],
        command="fs.create", payload={"path": "chapters/ch1.tex", "content": "hi"}, rationale="x",
    )
    with pytest.raises(TenantAccessError):
        bus.execute(user_id="user_b", envelope=env)


def test_path_traversal_is_rejected():
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(owner_id="user_a", title="Tesis A", permission_mode=PermissionMode.AUTO_PILOT)
    bus = CommandBus(repo=repo)
    env = CommandEnvelope(
        command_id="c2", workspace_id=ws.id, actor="agent", session_id="s1",
        declared_mode=PermissionMode.AUTO_PILOT,
        declared_groups=[CapabilityGroup.FILES_WRITE],
        command="fs.create", payload={"path": "../secrets.tex", "content": "bad"}, rationale="x",
    )
    with pytest.raises(InvalidPathError):
        bus.execute(user_id="user_a", envelope=env)


def test_approve_edits_checkpoint_undo_and_no_double_approval():
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(owner_id="user_a", title="Tesis A", permission_mode=PermissionMode.APPROVE_EDITS)
    bus = CommandBus(repo=repo)
    env = CommandEnvelope(
        command_id="c3", workspace_id=ws.id, actor="agent", session_id="s1",
        declared_mode=PermissionMode.APPROVE_EDITS,
        declared_groups=[CapabilityGroup.UI_THEME_SETTINGS],
        command="theme.set", payload={"theme": "sepia-reading"}, rationale="Reduce eye strain",
    )
    pending = bus.execute(user_id="user_a", envelope=env)
    assert pending.decision == "pending_approval"
    assert pending.approval_id is not None

    done = bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)
    assert done.decision == "executed"
    assert done.checkpoint_id is not None
    assert repo.get_workspace("user_a", ws.id).active_theme == "sepia-reading"

    with pytest.raises(ApprovalStateError):
        bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)

    restored = bus.undo_checkpoint("user_a", ws.id, done.checkpoint_id)
    assert restored.active_theme == "obsidian-dark-warm"
    assert len(repo.list_audit_logs("user_a", ws.id)) >= 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/backend/test_command_bus.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `WorkspaceRepository`, `InMemoryWorkspaceRepository`, and `CommandBus`**

Implement tenant ownership checks on every repository method, safe relative-path validation (rejecting `..`, leading `/`, `\x00`, empty segments), RFC 6902 JSON Patch `state_delta` computation on executed mutations, pre-mutation immutable `Checkpoint` capture, single-use approval resolution, and full `AuditEntry` logging for every `executed`, `pending_approval`, and `denied` command.

- [ ] **Step 4: Run test & lint to verify pass**

Run: `ruff check . && python3 -m pytest tests/backend/test_command_bus.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/adapters/ backend/app/services/ tests/backend/test_command_bus.py
git commit -m "feat(core): implement multi-tenant repository, command bus, checkpoints, and undo"
```

---

### Task 4: Vertical Timeline ↔ Modular LaTeX `\input{}` & Partial Compile Sync

**Files:**
- Create: `backend/app/services/timeline_latex.py`
- Test: `tests/backend/test_timeline_latex.py`

**Interfaces:**
- Consumes: `TimelineItem`, `WorkspaceFile` from `backend.app.domain.models`
- Produces:
  - `render_timeline_inputs(items: list[TimelineItem], files_by_id: dict[str, WorkspaceFile]) -> str`
  - `render_partial_includeonly(target_item_id: str, items: list[TimelineItem], files_by_id: dict[str, WorkspaceFile]) -> str`
  - `validate_reorder_ids(existing_ids: list[str], ordered_ids: list[str]) -> list[str]`

- [ ] **Step 1: Write the failing test (including Review Focus #3 duplicate timeline IDs)**

```python
# tests/backend/test_timeline_latex.py
import pytest
from backend.app.domain.models import TimelineItem, WorkspaceFile
from backend.app.services.timeline_latex import (
    render_partial_includeonly,
    render_timeline_inputs,
    validate_reorder_ids,
)


def test_timeline_syncs_only_latex_manuscript_items_and_skips_pdfs():
    files = {
        "f1": WorkspaceFile(id="f1", path="chapters/01_intro.tex", format_ext=".tex", content="Intro"),
        "f2": WorkspaceFile(id="f2", path="library/vaswani2017.pdf", format_ext=".pdf", content=""),
        "f3": WorkspaceFile(id="f3", path="chapters/02_method.tex", format_ext=".tex", content="Method"),
    }
    items = [
        TimelineItem(id="t1", title="Bab 1", position=0, linked_file_id="f1", kind="manuscript", include_in_latex=True),
        TimelineItem(id="t2", title="Vaswani PDF", position=1, linked_file_id="f2", kind="pdf", include_in_latex=False),
        TimelineItem(id="t3", title="Bab 2", position=2, linked_file_id="f3", kind="manuscript", include_in_latex=True),
    ]
    assert render_timeline_inputs(items, files) == "\\include{chapters/01_intro}\n\\include{chapters/02_method}"
    assert render_partial_includeonly("t3", items, files) == "\\includeonly{chapters/02_method}"


def test_duplicate_or_missing_reorder_ids_rejected():
    with pytest.raises(ValueError):
        validate_reorder_ids(["t1", "t2"], ["t1", "t1"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/backend/test_timeline_latex.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `backend/app/services/timeline_latex.py` and wire `timeline.reorder` validation in `CommandBus`**

Strip `.tex` suffix cleanly for `\include{...}` / `\includeonly{...}`, sort deterministically by `position`, exclude non-LaTeX / PDF library tabs, and enforce exact permutation on `validate_reorder_ids`.

- [ ] **Step 4: Run test & lint to verify pass**

Run: `ruff check . && python3 -m pytest tests/backend/test_timeline_latex.py tests/backend/test_command_bus.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/timeline_latex.py backend/app/services/command_bus.py tests/backend/test_timeline_latex.py
git commit -m "feat(timeline): sync swappable vertical timeline with modular LaTeX includes"
```

---

### Task 5: Strict `Cited-Only` Auto-Dafpus Engine (APA 7th Default + Non-DOI Deduplication)

**Files:**
- Create: `backend/app/services/auto_dafpus.py`
- Test: `tests/backend/test_auto_dafpus.py`

**Interfaces:**
- Consumes: `CitationStyle`, `LibraryItem` from `backend.app.domain.models`
- Produces:
  - `extract_cited_keys(tex_contents: list[str]) -> list[str]` (parses `\cite`, `\citep`, `\citet`, `\parencite`, `\textcite` comma-separated keys in order of appearance)
  - `normalize_and_deduplicate_library(items: list[LibraryItem]) -> list[LibraryItem]` (deduplicates by normalized DOI or normalized `(title, first_author, year)`, assigns deterministic collision-free `cite_key`s like `santoso2025`, `santoso2025b`)
  - `DafpusBuildResult(style: CitationStyle, cited_items: list[LibraryItem], uncited_keys: list[str], missing_keys: list[str], bibtex: str, formatted_entries: list[str])`
  - `build_strict_cited_dafpus(items: list[LibraryItem], tex_contents: list[str], style: CitationStyle = CitationStyle.APA7) -> DafpusBuildResult`

- [ ] **Step 1: Write the failing tests (including Review Focus #4)**

```python
# tests/backend/test_auto_dafpus.py
from backend.app.domain.models import CitationStyle, LibraryItem
from backend.app.services.auto_dafpus import build_strict_cited_dafpus, normalize_and_deduplicate_library


def test_non_doi_local_pdfs_get_unique_cite_keys_and_strict_cited_only_output():
    items = [
        LibraryItem(
            id="l1", source="upload", doi=None, cite_key="",
            title="Analisis Pembelajaran Mesin di Indonesia", authors=["Budi Santoso"], year=2025, venue="Jurnal Nasional",
        ),
        LibraryItem(
            id="l2", source="upload", doi=None, cite_key="",
            title="Optimasi Tata Letak Skripsi", authors=["Budi Santoso"], year=2025, venue="Prosiding Lokal",
        ),
        LibraryItem(
            id="l3", source="openalex", doi="10.1000/abc", cite_key="",
            title="Attention Is All You Need", authors=["Ashish Vaswani"], year=2017, venue="NeurIPS",
        ),
    ]
    cleaned = normalize_and_deduplicate_library(items)
    keys = [i.cite_key for i in cleaned]
    assert keys == ["santoso2025", "santoso2025b", "vaswani2017"]

    result = build_strict_cited_dafpus(
        cleaned,
        tex_contents=[r"Metode ini merujuk pada \cite{vaswani2017, santoso2025} dan \citep{ghost2099}."],
        style=CitationStyle.APA7,
    )
    # Strict Cited-Only: santoso2025b is NOT in final Dafpus, reported as uncited
    assert [i.cite_key for i in result.cited_items] == ["santoso2025", "vaswani2017"]  # APA7 alphabetical
    assert result.uncited_keys == ["santoso2025b"]
    assert result.missing_keys == ["ghost2099"]
    assert "santoso2025b" not in result.bibtex
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/backend/test_auto_dafpus.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `backend/app/services/auto_dafpus.py`**

Implement deterministic citation extraction regex across standard LaTeX/BibLaTeX commands, author-surname+year key normalization with `b`/`c` collision suffixes, DOI + fuzzy-title deduplication, style-aware sorting (alphabetical by first-author surname for `apa7`/`chicago`/`harvard`; order of first citation for `ieee`), clean BibTeX rendering, and formatted preview lines.

- [ ] **Step 4: Run test & lint to verify pass**

Run: `ruff check . && python3 -m pytest tests/backend/test_auto_dafpus.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/auto_dafpus.py tests/backend/test_auto_dafpus.py
git commit -m "feat(dafpus): add strict cited-only auto bibliography and non-DOI normalizer"
```

---

### Task 6: AG-UI SSE Event Hub, Deterministic Mock Agent & FastAPI HTTP Surface

**Files:**
- Create: `backend/app/services/event_hub.py`
- Create: `backend/app/adapters/mock_agent.py`
- Create: `backend/app/api/__init__.py`
- Create: `backend/app/api/app.py`
- Test: `tests/backend/test_api_and_mock_agent.py`

**Interfaces:**
- Consumes: `CommandBus`, `InMemoryWorkspaceRepository`, `build_strict_cited_dafpus`, `backend.app.domain.models`
- Produces:
  - `EventHub.publish(workspace_id: str, event: AgUiEvent) -> None` and `EventHub.history(workspace_id: str) -> list[AgUiEvent]` and async `EventHub.subscribe(workspace_id: str)`
  - `AgentRuntimeAdapter` Protocol + `DeterministicMockAgent.run_scenario(user_id: str, workspace_id: str, scenario: str, session_id: str) -> list[CommandResult]`
  - `create_app(repo: WorkspaceRepository | None = None) -> FastAPI` exposing:
    - `POST /api/v1/workspaces`
    - `GET /api/v1/workspaces/{workspace_id}`
    - `POST /api/v1/workspaces/{workspace_id}/commands`
    - `POST /api/v1/workspaces/{workspace_id}/approvals/{approval_id}`
    - `POST /api/v1/workspaces/{workspace_id}/checkpoints/{checkpoint_id}/undo`
    - `GET /api/v1/workspaces/{workspace_id}/dafpus`
    - `POST /api/v1/workspaces/{workspace_id}/agent/mock-run`
    - `GET /api/v1/workspaces/{workspace_id}/events` (SSE stream emitting `STATE_SNAPSHOT` + live `STATE_DELTA` / `COMPANION_STATE` / `APPROVAL_REQUIRED`)

- [ ] **Step 1: Write the failing end-to-end integration test**

```python
# tests/backend/test_api_and_mock_agent.py
from fastapi.testclient import TestClient
from backend.app.api.app import create_app


def test_full_mock_agent_scenario_policy_enforcement_and_agui_events():
    app = create_app()
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}

    ws = client.post("/api/v1/workspaces", json={"title": "Skripsi AI"}, headers=headers).json()
    ws_id = ws["id"]

    # Default mode is approve_edits -> mock scenario creates file & switches theme as pending approvals
    run = client.post(
        f"/api/v1/workspaces/{ws_id}/agent/mock-run",
        json={"scenario": "demo_edit_and_theme", "session_id": "s1"},
        headers=headers,
    )
    assert run.status_code == 200
    results = run.json()["results"]
    assert any(r["decision"] == "pending_approval" for r in results)

    # Approve first pending edit and verify state updated + companion events recorded
    approval_id = next(r["approval_id"] for r in results if r["approval_id"])
    approved = client.post(
        f"/api/v1/workspaces/{ws_id}/approvals/{approval_id}",
        json={"approve": True},
        headers=headers,
    )
    assert approved.status_code == 200
    assert approved.json()["decision"] == "executed"

    # Cross-tenant read must return 403
    denied = client.get(f"/api/v1/workspaces/{ws_id}", headers={"X-User-Id": "intruder"})
    assert denied.status_code == 403
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/backend/test_api_and_mock_agent.py -v`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: Implement `EventHub`, `DeterministicMockAgent`, and `create_app()`**

Wire `CommandBus` to publish `STATE_DELTA`, `APPROVAL_REQUIRED`, and `APPROVAL_RESOLVED` events to `EventHub`; make `DeterministicMockAgent` emit `COMPANION_STATE` transitions (`thinking` → `executing` / `waiting_approval` → `done`) across scripted scenarios (`demo_edit_and_theme`, `demo_read_only_violation`, `demo_timeline_swap`); expose clean HTTP status mapping (`403` on `TenantAccessError`, `400` on `InvalidPathError`, `409` on `ApprovalStateError`).

- [ ] **Step 4: Run full verify gate**

Run: `git diff --check && ruff check . && python3 -m pytest -q`
Expected: ALL PASS with zero warnings/errors.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/event_hub.py backend/app/adapters/mock_agent.py backend/app/api/ tests/backend/test_api_and_mock_agent.py
git commit -m "feat(api): add AG-UI event hub, deterministic mock agent, and FastAPI surface"
```
