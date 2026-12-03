from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend.app.adapters.repository import InMemoryWorkspaceRepository
from backend.app.api.app import create_app
from backend.app.domain.models import (
    AgUiEvent,
    CapabilityGroup,
    CitationStyle,
    CommandEnvelope,
    InvalidPathError,
    LibraryItem,
    PermissionMode,
    TimelineItem,
    WorkspaceFile,
    validate_relative_path,
)
from backend.app.services.auto_dafpus import (
    build_strict_cited_dafpus,
    extract_cited_keys,
    normalize_and_deduplicate_library,
)
from backend.app.services.command_bus import CommandBus, ReadOnlyWorkspaceError
from backend.app.services.event_hub import EventHub
from backend.app.services.timeline_latex import render_timeline_inputs, sync_main_tex


# --- C1: BibTeX / LaTeX Injection ---
def test_c1_bibtex_escapes_braces_comments_and_rejects_malicious_entry_type() -> None:
    with pytest.raises(ValueError):
        LibraryItem(
            id="bad_type",
            title="Valid",
            entry_type="article{pwn,}\n@preamble",
        )

    malicious = LibraryItem(
        id="l1",
        source="upload",
        doi=None,
        cite_key="",
        title=r"Deep Learning}, }\n@preamble{{\write18{id}}} % 100% #1 & $x_1$",
        authors=["Budi Santoso"],
        year=2025,
        venue="Jurnal_AI & ML #1",
        url="https://example.com/paper\n@preamble{bad}",
    )
    cleaned = normalize_and_deduplicate_library([malicious])
    res = build_strict_cited_dafpus(
        cleaned,
        tex_contents=[r"See \cite{santoso2025}."],
        style=CitationStyle.APA7,
    )
    # Must contain exactly ONE @article entry and ZERO injected @preamble
    assert res.bibtex.count("@article{") == 1
    assert "@preamble{" not in res.bibtex
    assert "\n@preamble" not in res.bibtex
    assert "\\%" in res.bibtex
    assert "\\&" in res.bibtex
    assert "\\#" in res.bibtex
    assert "\\}" in res.bibtex


# --- H4: \\% comment leak, order-independent dedup, non-Latin dedup, cite_key preservation ---
def test_h4_double_backslash_comment_does_not_leak_uncited_key() -> None:
    tex = [r"Line ending with break \\% \cite{secret_uncited}" + "\n" + r"Real \cite{real2025}."]
    assert extract_cited_keys(tex) == ["real2025"]
    # Escaped percent \% IS not a comment
    tex2 = [r"Accuracy is 95\% \cite{real2025}."]
    assert extract_cited_keys(tex2) == ["real2025"]


def test_h4_order_independent_doi_dedup_and_non_latin_isolation_and_key_preservation() -> None:
    # Non-DOI first, then DOI for same paper -> MUST deduplicate to 1 and preserve DOI
    non_doi = LibraryItem(
        id="l1",
        source="upload",
        doi=None,
        cite_key="",
        title="Attention Is All You Need",
        authors=["Ashish Vaswani"],
        year=2017,
        venue="NeurIPS",
    )
    with_doi = LibraryItem(
        id="l2",
        source="openalex",
        doi="10.1000/xyz",
        cite_key="",
        title="Attention Is All You Need",
        authors=["Ashish Vaswani"],
        year=2017,
        venue="NeurIPS",
    )
    cleaned_fwd = normalize_and_deduplicate_library([non_doi, with_doi])
    cleaned_rev = normalize_and_deduplicate_library([with_doi, non_doi])
    assert len(cleaned_fwd) == 1
    assert len(cleaned_rev) == 1
    assert cleaned_fwd[0].doi == "10.1000/xyz"

    # Two distinct non-Latin non-DOI papers must NOT collide and delete each other
    jp1 = LibraryItem(id="j1", title="機械学習の基礎", authors=["田中太郎"], year=2024)
    jp2 = LibraryItem(id="j2", title="深層学習の応用", authors=["佐藤花子"], year=2024)
    cleaned_jp = normalize_and_deduplicate_library([jp1, jp2])
    assert len(cleaned_jp) == 2
    assert len({item.cite_key for item in cleaned_jp}) == 2

    # Existing valid cite_key with underscore/case must be preserved for \cite{} matching
    zotero_item = LibraryItem(
        id="z1",
        source="zotero",
        cite_key="Vaswani_2017",
        title="Attention Is All You Need",
        authors=["Ashish Vaswani"],
        year=2017,
    )
    cleaned_z = normalize_and_deduplicate_library([zotero_item])
    assert cleaned_z[0].cite_key == "Vaswani_2017"
    res = build_strict_cited_dafpus(cleaned_z, [r"\cite{Vaswani_2017}"])
    assert [i.cite_key for i in res.cited_items] == ["Vaswani_2017"]
    assert res.missing_keys == []

    # APA "Last, First" author formatting
    apa_item = LibraryItem(
        id="a1",
        title="Studi",
        authors=["Santoso, Budi"],
        year=2025,
    )
    res_apa = build_strict_cited_dafpus([apa_item], [r"\cite{santoso2025}"])
    assert res_apa.formatted_entries[0].startswith("Santoso, B. (2025).")


# --- H1: Atomic approval resolution & no orphan checkpoints on handler failure ---
def test_h1_failed_dispatch_leaves_no_orphan_checkpoint_and_does_not_burn_approval() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Tesis",
        permission_mode=PermissionMode.APPROVE_EDITS,
    )
    bus = CommandBus(repo=repo)

    # Seed file in auto_pilot then switch back to approve_edits
    repo.save_workspace("user_a", ws.model_copy(update={"permission_mode": PermissionMode.AUTO_PILOT}))
    created = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c1",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/ch1.tex", "content": "v1"},
            rationale="seed",
        ),
    )
    file_id = created.data["file_id"]
    ws_after_seed = repo.get_workspace("user_a", ws.id)
    repo.save_workspace(
        "user_a",
        ws_after_seed.model_copy(update={"permission_mode": PermissionMode.APPROVE_EDITS}),
    )

    # Queue an edit on file_id, then delete file_id before resolving approval
    pending = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c2",
            workspace_id=ws.id,
            actor="agent",
            session_id="s1",
            declared_mode=PermissionMode.APPROVE_EDITS,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="files.edit",
            payload={"file_id": file_id, "content": "v2"},
            rationale="edit",
        ),
    )
    assert pending.approval_id is not None

    # Remove the file directly so resolving the queued edit will fail
    ws_cur = repo.get_workspace("user_a", ws.id)
    repo.save_workspace("user_a", ws_cur.model_copy(update={"files": {}}))

    cp_count_before = len(repo.list_checkpoints("user_a", ws.id))
    with pytest.raises(LookupError):
        bus.resolve_approval("user_a", ws.id, pending.approval_id, approve=True)

    # No orphan checkpoint should be created and approval should not be falsely marked approved
    assert len(repo.list_checkpoints("user_a", ws.id)) == cp_count_before
    apr = repo.get_pending_approval("user_a", ws.id, pending.approval_id)
    assert apr is not None
    assert apr.status == "pending"


# --- H2: Concurrent single-use approval CAS ---
def test_h2_concurrent_approval_resolution_executes_exactly_once() -> None:
    app = create_app()
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}
    ws = client.post("/api/v1/workspaces", json={"title": "Race Test"}, headers=headers).json()
    ws_id = ws["id"]

    pending = client.post(
        f"/api/v1/workspaces/{ws_id}/commands",
        json={
            "command_id": "cmd_race",
            "workspace_id": ws_id,
            "actor": "agent",
            "session_id": "s1",
            "declared_mode": "approve_edits",
            "declared_groups": ["ui.theme_settings"],
            "command": "theme.set",
            "payload": {"theme": "sepia-reading"},
            "rationale": "race",
        },
        headers=headers,
    ).json()
    apr_id = pending["approval_id"]

    def _hit(_: int) -> int:
        r = client.post(
            f"/api/v1/workspaces/{ws_id}/approvals/{apr_id}",
            json={"approve": True},
            headers=headers,
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        codes = list(pool.map(_hit, range(8)))

    assert codes.count(200) == 1
    assert codes.count(409) == 7


# --- H3: undo_checkpoint blocked in READ_ONLY and preserves permission_mode ---
def test_h3_undo_cannot_bypass_read_only_or_revert_permission_mode() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Lock Test",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    bus = CommandBus(repo=repo)
    res = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c1",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.UI_THEME_SETTINGS],
            command="theme.set",
            payload={"theme": "sepia-reading"},
            rationale="change theme",
        ),
    )
    assert res.checkpoint_id is not None

    # Lock workspace to READ_ONLY -> undo MUST be rejected
    cur = repo.get_workspace("user_a", ws.id)
    repo.save_workspace(
        "user_a",
        cur.model_copy(update={"permission_mode": PermissionMode.READ_ONLY}),
    )
    with pytest.raises(ReadOnlyWorkspaceError):
        bus.undo_checkpoint("user_a", ws.id, res.checkpoint_id)
    assert repo.get_workspace("user_a", ws.id).permission_mode == PermissionMode.READ_ONLY

    # Switch to APPROVE_EDITS -> undo restores theme, MUST preserve APPROVE_EDITS (not auto_pilot!)
    cur2 = repo.get_workspace("user_a", ws.id)
    repo.save_workspace(
        "user_a",
        cur2.model_copy(update={"permission_mode": PermissionMode.APPROVE_EDITS}),
    )
    restored = bus.undo_checkpoint("user_a", ws.id, res.checkpoint_id)
    assert restored.active_theme == "obsidian-dark-warm"
    assert restored.permission_mode == PermissionMode.APPROVE_EDITS


# --- H5: EventHub workspace_id mismatch & cross-thread async delivery ---
def test_h5_event_hub_rejects_mismatched_workspace_and_delivers_cross_thread() -> None:
    hub = EventHub()
    wrong_ev = AgUiEvent(
        event_id="ev_1",
        workspace_id="ws_other",
        event_type="COMPANION_STATE",
        payload={"state": "idle"},
    )
    with pytest.raises(ValueError):
        hub.publish("ws_target", wrong_ev)

    async def _run_cross_thread() -> AgUiEvent:
        received: list[AgUiEvent] = []

        async def _consumer() -> None:
            async for ev in hub.subscribe("ws_live"):
                received.append(ev)
                break

        task = asyncio.create_task(_consumer())
        await asyncio.sleep(0.02)

        def _publish_from_thread() -> None:
            hub.publish(
                "ws_live",
                AgUiEvent(
                    event_id="ev_thread",
                    workspace_id="ws_live",
                    event_type="COMPANION_STATE",
                    payload={"state": "done"},
                ),
            )

        await asyncio.to_thread(_publish_from_thread)
        await asyncio.wait_for(task, timeout=1.0)
        return received[0]

    delivered = asyncio.run(_run_cross_thread())
    assert delivered.event_id == "ev_thread"


# --- H6 & M1: Duplicate paths, dangling timeline, main.tex sync, payload validation ---
def test_h6_and_m1_file_timeline_invariants_and_strict_payload_validation() -> None:
    # Control chars & Windows drive letters rejected
    with pytest.raises(InvalidPathError):
        validate_relative_path("chapters/a\nb.tex")
    with pytest.raises(InvalidPathError):
        validate_relative_path("C:evil.tex")

    # Empty stem .tex and recursive main.tex rejected in render_timeline_inputs
    bad_files = {
        "f1": WorkspaceFile(id="f1", path=".tex", format_ext=".tex", content=""),
        "f2": WorkspaceFile(id="f2", path="main.tex", format_ext=".tex", content=""),
    }
    with pytest.raises(ValueError):
        render_timeline_inputs(
            [TimelineItem(id="t1", title="Bad", position=0, linked_file_id="f1")],
            bad_files,
        )
    with pytest.raises(ValueError):
        render_timeline_inputs(
            [TimelineItem(id="t2", title="Self", position=0, linked_file_id="f2")],
            bad_files,
        )

    # sync_main_tex inserts before \end{document} when markers missing
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="Sync",
        permission_mode=PermissionMode.AUTO_PILOT,
    )
    bus = CommandBus(repo=repo)
    f1 = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c1",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.create",
            payload={"path": "chapters/01_intro.tex", "content": "Intro"},
            rationale="ch1",
        ),
    ).data["file_id"]

    # Duplicate path rejected
    with pytest.raises(ValueError):
        bus.execute(
            "user_a",
            CommandEnvelope(
                command_id="c_dup",
                workspace_id=ws.id,
                actor="human",
                session_id="s1",
                declared_mode=PermissionMode.AUTO_PILOT,
                declared_groups=[CapabilityGroup.FILES_WRITE],
                command="fs.create",
                payload={"path": "chapters/01_intro.tex", "content": "Dup"},
                rationale="dup",
            ),
        )

    # Non-existent linked_file_id rejected on timeline.add
    with pytest.raises(ValueError):
        bus.execute(
            "user_a",
            CommandEnvelope(
                command_id="c_bad_tl",
                workspace_id=ws.id,
                actor="human",
                session_id="s1",
                declared_mode=PermissionMode.AUTO_PILOT,
                declared_groups=[CapabilityGroup.TIMELINE_WRITE],
                command="timeline.add",
                payload={"title": "Ghost", "linked_file_id": "nonexistent"},
                rationale="bad link",
            ),
        )

    # Link valid file, rename it to unsafe LaTeX path -> MUST be rejected cleanly!
    tl_id = bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c_tl",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.TIMELINE_WRITE],
            command="timeline.add",
            payload={"title": "Bab 1", "linked_file_id": f1},
            rationale="add",
        ),
    ).data["item_id"]

    with pytest.raises(ValueError):
        bus.execute(
            "user_a",
            CommandEnvelope(
                command_id="c_ren_bad",
                workspace_id=ws.id,
                actor="agent",
                session_id="s1",
                declared_mode=PermissionMode.AUTO_PILOT,
                declared_groups=[CapabilityGroup.FILES_WRITE],
                command="fs.rename",
                payload={"file_id": f1, "new_path": "chapters/01_{evil}.tex"},
                rationale="poison",
            ),
        )

    # Valid rename updates main.tex automatically
    bus.execute(
        "user_a",
        CommandEnvelope(
            command_id="c_ren_ok",
            workspace_id=ws.id,
            actor="human",
            session_id="s1",
            declared_mode=PermissionMode.AUTO_PILOT,
            declared_groups=[CapabilityGroup.FILES_WRITE],
            command="fs.rename",
            payload={"file_id": f1, "new_path": "chapters/01_renamed.tex"},
            rationale="rename",
        ),
    )
    state_after_ren = repo.get_workspace("user_a", ws.id)
    main_tex = next(f for f in state_after_ren.files.values() if f.path == "main.tex")
    assert "\\include{chapters/01_renamed}" in main_tex.content
    assert "01_intro" not in main_tex.content

    # Blank timeline.rename title rejected
    with pytest.raises(ValueError):
        bus.execute(
            "user_a",
            CommandEnvelope(
                command_id="c_blank_tl",
                workspace_id=ws.id,
                actor="human",
                session_id="s1",
                declared_mode=PermissionMode.AUTO_PILOT,
                declared_groups=[CapabilityGroup.TIMELINE_WRITE],
                command="timeline.rename",
                payload={"item_id": tl_id, "title": "   "},
                rationale="blank",
            ),
        )

    # sync_main_tex inserts before \end{document} when main.tex has no markers
    custom_ws = state_after_ren.model_copy(
        update={
            "files": {
                **state_after_ren.files,
                main_tex.id: main_tex.model_copy(
                    update={"content": "\\documentclass{report}\n\\begin{document}\n\\end{document}\n"}
                ),
            }
        }
    )
    synced_custom, _ = sync_main_tex(custom_ws)
    synced_main = next(f for f in synced_custom.files.values() if f.path == "main.tex")
    assert synced_main.content.index("\\include{chapters/01_renamed}") < synced_main.content.index(
        "\\end{document}"
    )

    # Missing required payload key over HTTP returns 400 (NOT 404 or 500)
    app = create_app(repo=repo)
    client = TestClient(app)
    headers = {"X-User-Id": "user_a"}
    missing_field = client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "c_missing",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["ui.theme_settings"],
            "command": "theme.set",
            "payload": {},
            "rationale": "missing theme",
        },
        headers=headers,
    )
    assert missing_field.status_code == 400

    bad_layout = client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "c_bad_layout",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["ui.theme_settings"],
            "command": "ui.layout",
            "payload": {"layout": 123},
            "rationale": "bad layout type",
        },
        headers=headers,
    )
    assert bad_layout.status_code == 400


# --- M3: IEEE Auto-Dafpus endpoint follows Vertical Timeline order ---
def test_m3_ieee_dafpus_endpoint_respects_timeline_order() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="user_a",
        title="IEEE Order",
        permission_mode=PermissionMode.AUTO_PILOT,
        citation_style=CitationStyle.IEEE,
    )
    repo.save_workspace(
        "user_a",
        ws.model_copy(
            update={
                "library": [
                    LibraryItem(
                        id="l1",
                        title="Alpha Study",
                        authors=["Andi Alpha"],
                        year=2023,
                    ),
                    LibraryItem(
                        id="l2",
                        title="Zeta Study",
                        authors=["Zaki Zeta"],
                        year=2024,
                    ),
                ]
            }
        ),
    )
    app = create_app(repo=repo)
    client = TestClient(app)
    headers = {"X-User-Id": "user_a"}

    # Alphabetically 01_a.tex comes BEFORE 02_b.tex, but we place 02_b.tex FIRST in timeline!
    f_a = client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "fa",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["files.write"],
            "command": "fs.create",
            "payload": {"path": "chapters/01_a.tex", "content": r"\cite{alpha2023}"},
            "rationale": "a",
        },
        headers=headers,
    ).json()["data"]["file_id"]
    f_b = client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "fb",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["files.write"],
            "command": "fs.create",
            "payload": {"path": "chapters/02_b.tex", "content": r"\cite{zeta2024}"},
            "rationale": "b",
        },
        headers=headers,
    ).json()["data"]["file_id"]

    # Add f_b at position 0, f_a at position 1
    client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "tb",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["timeline.write"],
            "command": "timeline.add",
            "payload": {"title": "First Chapter", "linked_file_id": f_b},
            "rationale": "first",
        },
        headers=headers,
    )
    client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "ta",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["timeline.write"],
            "command": "timeline.add",
            "payload": {"title": "Second Chapter", "linked_file_id": f_a},
            "rationale": "second",
        },
        headers=headers,
    )

    dafpus = client.get(f"/api/v1/workspaces/{ws.id}/dafpus", headers=headers).json()
    assert [i["cite_key"] for i in dafpus["cited_items"]] == ["zeta2024", "alpha2023"]

    # Excluded timeline .tex draft (include_in_latex=False) must NOT be scanned into Dafpus
    f_draft = client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "fdraft",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["files.write"],
            "command": "fs.create",
            "payload": {"path": "notes/scratch.tex", "content": r"\cite{scratch_ghost}"},
            "rationale": "scratch",
        },
        headers=headers,
    ).json()["data"]["file_id"]
    client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "tdraft",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["timeline.write"],
            "command": "timeline.add",
            "payload": {
                "title": "Scratch Notes",
                "linked_file_id": f_draft,
                "kind": "notes",
                "include_in_latex": False,
            },
            "rationale": "excluded note",
        },
        headers=headers,
    )
    dafpus2 = client.get(f"/api/v1/workspaces/{ws.id}/dafpus", headers=headers).json()
    assert "scratch_ghost" not in dafpus2["missing_keys"]
