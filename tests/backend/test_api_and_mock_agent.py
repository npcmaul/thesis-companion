from __future__ import annotations

import json

from fastapi.testclient import TestClient

from backend.app.adapters.repository import InMemoryWorkspaceRepository
from backend.app.api.app import create_app
from backend.app.domain.models import LibraryItem


def test_full_mock_agent_scenario_policy_enforcement_and_agui_events() -> None:
    app = create_app()
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}

    ws = client.post("/api/v1/workspaces", json={"title": "Skripsi AI"}, headers=headers).json()
    ws_id = ws["id"]

    # Default mode is approve_edits -> mock scenario creates file & switches theme as pending
    run = client.post(
        f"/api/v1/workspaces/{ws_id}/agent/mock-run",
        json={"scenario": "demo_edit_and_theme", "session_id": "s1"},
        headers=headers,
    )
    assert run.status_code == 200
    results = run.json()["results"]
    assert len(results) == 2
    assert all(r["decision"] == "pending_approval" for r in results)

    # Approve first pending edit and verify state updated + replay returns 409
    approval_id = results[0]["approval_id"]
    approved = client.post(
        f"/api/v1/workspaces/{ws_id}/approvals/{approval_id}",
        json={"approve": True},
        headers=headers,
    )
    assert approved.status_code == 200
    body = approved.json()
    assert body["decision"] == "executed"
    assert body["checkpoint_id"] is not None

    replay = client.post(
        f"/api/v1/workspaces/{ws_id}/approvals/{approval_id}",
        json={"approve": True},
        headers=headers,
    )
    assert replay.status_code == 409

    # 1-Click Undo via HTTP restores workspace state
    undo = client.post(
        f"/api/v1/workspaces/{ws_id}/checkpoints/{body['checkpoint_id']}/undo",
        headers=headers,
    )
    assert undo.status_code == 200
    assert undo.json()["files"] == {}

    # SSE stream delivers STATE_SNAPSHOT + COMPANION_STATE + APPROVAL_* + STATE_DELTA frames
    sse = client.get(
        f"/api/v1/workspaces/{ws_id}/events",
        params={"replay_only": "true"},
        headers=headers,
    )
    assert sse.status_code == 200
    assert sse.headers["content-type"].startswith("text/event-stream")
    event_types = [
        line.split(": ", 1)[1].strip()
        for line in sse.text.splitlines()
        if line.startswith("event: ")
    ]
    assert event_types[0] == "STATE_SNAPSHOT"
    assert "COMPANION_STATE" in event_types
    assert "APPROVAL_REQUIRED" in event_types
    assert "APPROVAL_RESOLVED" in event_types
    assert "STATE_DELTA" in event_types

    # Cross-tenant read, mock-run, and SSE subscribe MUST return 403
    intruder = {"X-User-Id": "intruder"}
    assert client.get(f"/api/v1/workspaces/{ws_id}", headers=intruder).status_code == 403
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/agent/mock-run",
            json={"scenario": "demo_edit_and_theme", "session_id": "bad"},
            headers=intruder,
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/workspaces/{ws_id}/events",
            params={"replay_only": "true"},
            headers=intruder,
        ).status_code
        == 403
    )


def test_http_error_mappings_and_route_workspace_spoofing_protection() -> None:
    app = create_app()
    client = TestClient(app)

    # Missing auth header -> 401
    assert client.post("/api/v1/workspaces", json={"title": "Anon"}).status_code == 401

    headers = {"X-User-Id": "researcher_1"}
    ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Auto Tesis", "permission_mode": "auto_pilot"},
        headers=headers,
    ).json()
    ws_id = ws["id"]

    # Path traversal -> 400
    bad_path = client.post(
        f"/api/v1/workspaces/{ws_id}/commands",
        json={
            "command_id": "cmd_bad",
            "workspace_id": ws_id,
            "actor": "agent",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["files.write"],
            "command": "fs.create",
            "payload": {"path": "../escape.tex", "content": "x"},
            "rationale": "bad",
        },
        headers=headers,
    )
    assert bad_path.status_code == 400

    # Body workspace_id != route workspace_id -> 400
    spoof = client.post(
        f"/api/v1/workspaces/{ws_id}/commands",
        json={
            "command_id": "cmd_spoof",
            "workspace_id": "ws_different",
            "actor": "agent",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["workspace.read"],
            "command": "fs.list",
            "payload": {},
            "rationale": "spoof",
        },
        headers=headers,
    )
    assert spoof.status_code == 400


def test_dafpus_endpoint_returns_strict_cited_only_bibliography() -> None:
    repo = InMemoryWorkspaceRepository()
    ws = repo.create_workspace(
        owner_id="researcher_1",
        title="Skripsi",
        permission_mode="auto_pilot",  # type: ignore[arg-type]
    )
    seeded = ws.model_copy(
        update={
            "library": [
                LibraryItem(
                    id="l1",
                    source="upload",
                    doi=None,
                    cite_key="",
                    title="Studi Lokal Pertama",
                    authors=["Budi Santoso"],
                    year=2025,
                    venue="Jurnal AI",
                ),
                LibraryItem(
                    id="l2",
                    source="upload",
                    doi=None,
                    cite_key="",
                    title="Studi Lokal Kedua",
                    authors=["Budi Santoso"],
                    year=2025,
                    venue="Jurnal AI",
                ),
            ]
        }
    )
    repo.save_workspace("researcher_1", seeded)

    app = create_app(repo=repo)
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}

    create_resp = client.post(
        f"/api/v1/workspaces/{ws.id}/commands",
        json={
            "command_id": "cmd_ch1",
            "workspace_id": ws.id,
            "actor": "human",
            "session_id": "s1",
            "declared_mode": "auto_pilot",
            "declared_groups": ["files.write"],
            "command": "fs.create",
            "payload": {
                "path": "chapters/01_intro.tex",
                "content": r"Rujukan utama adalah \cite{santoso2025}.",
            },
            "rationale": "write chapter",
        },
        headers=headers,
    )
    assert create_resp.status_code == 200

    dafpus_resp = client.get(f"/api/v1/workspaces/{ws.id}/dafpus", headers=headers)
    assert dafpus_resp.status_code == 200
    data = dafpus_resp.json()
    assert [item["cite_key"] for item in data["cited_items"]] == ["santoso2025"]
    assert data["uncited_keys"] == ["santoso2025b"]
    assert "santoso2025b" not in data["bibtex"]

    # Confirm valid JSON in SSE data frames too
    sse = client.get(
        f"/api/v1/workspaces/{ws.id}/events",
        params={"replay_only": "true"},
        headers=headers,
    )
    data_lines = [line[6:] for line in sse.text.splitlines() if line.startswith("data: ")]
    assert data_lines
    parsed = json.loads(data_lines[0])
    assert parsed["event_type"] == "STATE_SNAPSHOT"


def test_read_only_violation_and_timeline_swap_mock_scenarios() -> None:
    app = create_app()
    client = TestClient(app)
    headers = {"X-User-Id": "researcher_1"}

    # Read-only violation scenario -> denied
    ro_ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Locked", "permission_mode": "read_only"},
        headers=headers,
    ).json()
    ro_run = client.post(
        f"/api/v1/workspaces/{ro_ws['id']}/agent/mock-run",
        json={"scenario": "demo_read_only_violation", "session_id": "s_ro"},
        headers=headers,
    )
    assert ro_run.status_code == 200
    assert ro_run.json()["results"][0]["decision"] == "denied"

    # Timeline swap scenario in auto_pilot -> swaps and updates main.tex
    auto_ws = client.post(
        "/api/v1/workspaces",
        json={"title": "Auto Timeline", "permission_mode": "auto_pilot"},
        headers=headers,
    ).json()
    ws_id = auto_ws["id"]
    for idx, name in enumerate(["01_intro", "02_method"], start=1):
        f_res = client.post(
            f"/api/v1/workspaces/{ws_id}/commands",
            json={
                "command_id": f"cf_{idx}",
                "workspace_id": ws_id,
                "actor": "human",
                "session_id": "s_tl",
                "declared_mode": "auto_pilot",
                "declared_groups": ["files.write"],
                "command": "fs.create",
                "payload": {"path": f"chapters/{name}.tex", "content": name},
                "rationale": "seed",
            },
            headers=headers,
        ).json()
        client.post(
            f"/api/v1/workspaces/{ws_id}/commands",
            json={
                "command_id": f"ct_{idx}",
                "workspace_id": ws_id,
                "actor": "human",
                "session_id": "s_tl",
                "declared_mode": "auto_pilot",
                "declared_groups": ["timeline.write"],
                "command": "timeline.add",
                "payload": {"title": f"Bab {idx}", "linked_file_id": f_res["data"]["file_id"]},
                "rationale": "seed timeline",
            },
            headers=headers,
        )

    swap_run = client.post(
        f"/api/v1/workspaces/{ws_id}/agent/mock-run",
        json={"scenario": "demo_timeline_swap", "session_id": "s_tl"},
        headers=headers,
    )
    assert swap_run.status_code == 200
    assert swap_run.json()["results"][0]["decision"] == "executed"
    assert (
        swap_run.json()["results"][0]["data"]["latex_includes"]
        == "\\include{chapters/02_method}\n\\include{chapters/01_intro}"
    )
