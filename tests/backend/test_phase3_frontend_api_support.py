from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.api.app import create_app


def test_frontend_workspace_list_mode_switch_approvals_checkpoints_and_audit() -> None:
    app = create_app()
    client = TestClient(app)
    hdr_a = {"X-User-Id": "researcher_a"}
    hdr_b = {"X-User-Id": "researcher_b"}

    ws1 = client.post(
        "/api/v1/workspaces",
        json={"title": "Skripsi A", "permission_mode": "approve_edits"},
        headers=hdr_a,
    ).json()
    ws2 = client.post(
        "/api/v1/workspaces",
        json={"title": "Skripsi B", "permission_mode": "auto_pilot"},
        headers=hdr_b,
    ).json()

    # List workspaces is strictly tenant-scoped
    list_a = client.get("/api/v1/workspaces", headers=hdr_a)
    assert list_a.status_code == 200
    assert [w["id"] for w in list_a.json()] == [ws1["id"]]

    # Trigger pending approval in approve_edits mode
    cmd_res = client.post(
        f"/api/v1/workspaces/{ws1['id']}/commands",
        json={
            "command_id": "cmd_create_1",
            "workspace_id": ws1["id"],
            "actor": "human",
            "session_id": "ui_1",
            "declared_mode": "approve_edits",
            "declared_groups": ["files.write"],
            "command": "fs.create",
            "payload": {"path": "chapters/01_intro.tex", "content": "Hello"},
            "rationale": "Create Bab 1",
        },
        headers=hdr_a,
    ).json()
    assert cmd_res["decision"] == "pending_approval"
    apr_id = cmd_res["approval_id"]

    # List approvals returns pending item for owner, 403 for intruder
    aprs = client.get(f"/api/v1/workspaces/{ws1['id']}/approvals", headers=hdr_a)
    assert aprs.status_code == 200
    assert len(aprs.json()) == 1
    assert aprs.json()[0]["approval_id"] == apr_id
    assert (
        client.get(f"/api/v1/workspaces/{ws1['id']}/approvals", headers=hdr_b).status_code == 403
    )

    # Approve -> creates checkpoint & audit entries
    resolved = client.post(
        f"/api/v1/workspaces/{ws1['id']}/approvals/{apr_id}",
        json={"approve": True},
        headers=hdr_a,
    ).json()
    assert resolved["decision"] == "executed"

    cps = client.get(f"/api/v1/workspaces/{ws1['id']}/checkpoints", headers=hdr_a)
    assert cps.status_code == 200
    assert len(cps.json()) == 1
    assert cps.json()[0]["id"] == resolved["checkpoint_id"]

    audits = client.get(f"/api/v1/workspaces/{ws1['id']}/audit", headers=hdr_a)
    assert audits.status_code == 200
    assert len(audits.json()) >= 2

    # Switch permission mode explicitly (owner only)
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws1['id']}/permission-mode",
            json={"permission_mode": "auto_pilot"},
            headers=hdr_b,
        ).status_code
        == 403
    )
    switched = client.patch(
        f"/api/v1/workspaces/{ws1['id']}/permission-mode",
        json={"permission_mode": "auto_pilot"},
        headers=hdr_a,
    )
    assert switched.status_code == 200
    assert switched.json()["permission_mode"] == "auto_pilot"

    # Cross-tenant isolation check on ws2
    assert client.get(f"/api/v1/workspaces/{ws2['id']}/checkpoints", headers=hdr_a).status_code == 403

    # CORS allows localhost dev frontend origin, rejects arbitrary origin
    preflight_ok = client.options(
        "/api/v1/workspaces",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "X-User-Id",
        },
    )
    assert preflight_ok.headers.get("access-control-allow-origin") == "http://localhost:5173"

    preflight_bad = client.options(
        "/api/v1/workspaces",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in preflight_bad.headers
