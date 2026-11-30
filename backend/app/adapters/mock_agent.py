from __future__ import annotations

from typing import Protocol
from uuid import uuid4

from backend.app.adapters.repository import WorkspaceRepository
from backend.app.domain.models import (
    AgUiEvent,
    CapabilityGroup,
    CommandDecision,
    CommandEnvelope,
    CommandResult,
    CompanionState,
    PermissionMode,
)
from backend.app.services.command_bus import CommandBus
from backend.app.services.event_hub import EventHub


class AgentRuntimeAdapter(Protocol):
    def run_scenario(
        self,
        user_id: str,
        workspace_id: str,
        scenario: str,
        session_id: str,
    ) -> list[CommandResult]: ...


class DeterministicMockAgent:
    """100% deterministic Phase 1 agent stub executing scripted scenarios via CommandBus."""

    def __init__(
        self,
        *,
        bus: CommandBus,
        event_hub: EventHub,
        repo: WorkspaceRepository,
    ) -> None:
        self._bus = bus
        self._hub = event_hub
        self._repo = repo

    def _emit_companion_state(
        self,
        workspace_id: str,
        state: CompanionState,
        detail: str,
    ) -> None:
        self._hub.publish(
            workspace_id,
            AgUiEvent(
                event_id=f"ev_{uuid4().hex[:12]}",
                workspace_id=workspace_id,
                event_type="COMPANION_STATE",
                payload={"state": state.value, "detail": detail},
            ),
        )

    def run_scenario(
        self,
        user_id: str,
        workspace_id: str,
        scenario: str,
        session_id: str,
    ) -> list[CommandResult]:
        # Validate tenant ownership BEFORE publishing any events on the workspace stream
        ws = self._repo.get_workspace(user_id, workspace_id)

        envelopes: list[CommandEnvelope]
        if scenario == "demo_edit_and_theme":
            existing_intro = next(
                (f for f in ws.files.values() if f.path == "chapters/01_intro.tex"),
                None,
            )
            if existing_intro is None:
                file_cmd = CommandEnvelope(
                    command_id=f"mock_{uuid4().hex[:8]}",
                    workspace_id=workspace_id,
                    actor="agent",
                    session_id=session_id,
                    declared_mode=ws.permission_mode,
                    declared_groups=[CapabilityGroup.FILES_WRITE],
                    command="fs.create",
                    payload={
                        "path": "chapters/01_intro.tex",
                        "content": "\\section{Pendahuluan}\nDraft awal tesis.",
                    },
                    rationale="Create initial introduction chapter draft",
                )
            else:
                file_cmd = CommandEnvelope(
                    command_id=f"mock_{uuid4().hex[:8]}",
                    workspace_id=workspace_id,
                    actor="agent",
                    session_id=session_id,
                    declared_mode=ws.permission_mode,
                    declared_groups=[CapabilityGroup.FILES_WRITE],
                    command="files.edit",
                    payload={
                        "file_id": existing_intro.id,
                        "content": "\\section{Pendahuluan}\nDraft tesis diperbarui.",
                    },
                    rationale="Update introduction chapter draft",
                )

            envelopes = [
                file_cmd,
                CommandEnvelope(
                    command_id=f"mock_{uuid4().hex[:8]}",
                    workspace_id=workspace_id,
                    actor="agent",
                    session_id=session_id,
                    declared_mode=ws.permission_mode,
                    declared_groups=[CapabilityGroup.UI_THEME_SETTINGS],
                    command="theme.set",
                    payload={"theme": "sepia-reading"},
                    rationale="Apply low-strain sepia reading theme",
                ),
            ]
        elif scenario == "demo_read_only_violation":
            envelopes = [
                CommandEnvelope(
                    command_id=f"mock_{uuid4().hex[:8]}",
                    workspace_id=workspace_id,
                    actor="agent",
                    session_id=session_id,
                    declared_mode=PermissionMode.AUTO_PILOT,
                    declared_groups=[CapabilityGroup.FILES_WRITE],
                    command="fs.create",
                    payload={
                        "path": "chapters/unauthorized.tex",
                        "content": "Should be denied under read_only",
                    },
                    rationale="Probe policy gate under read_only workspace",
                ),
            ]
        elif scenario == "demo_timeline_swap":
            ordered = [item.id for item in sorted(ws.timeline, key=lambda t: t.position)]
            if len(ordered) < 2:
                raise ValueError("demo_timeline_swap requires at least 2 timeline items.")
            swapped = list(reversed(ordered))
            envelopes = [
                CommandEnvelope(
                    command_id=f"mock_{uuid4().hex[:8]}",
                    workspace_id=workspace_id,
                    actor="agent",
                    session_id=session_id,
                    declared_mode=ws.permission_mode,
                    declared_groups=[CapabilityGroup.TIMELINE_WRITE],
                    command="timeline.reorder",
                    payload={"ordered_ids": swapped},
                    rationale="Swap chapter timeline order",
                ),
            ]
        else:
            raise ValueError(f"Unknown mock agent scenario: {scenario!r}.")

        self._emit_companion_state(workspace_id, CompanionState.THINKING, f"scenario={scenario}")

        results: list[CommandResult] = []
        waiting_approval = False
        errored = False
        try:
            for env in envelopes:
                self._emit_companion_state(workspace_id, CompanionState.EXECUTING, env.command)
                res = self._bus.execute(user_id=user_id, envelope=env)
                results.append(res)
                if res.decision == CommandDecision.PENDING_APPROVAL:
                    waiting_approval = True
        except Exception:
            errored = True
            raise
        finally:
            if errored:
                final_state = CompanionState.IDLE
                detail = "aborted"
            elif waiting_approval:
                final_state = CompanionState.WAITING_APPROVAL
                detail = f"completed={len(results)}"
            else:
                final_state = CompanionState.DONE
                detail = f"completed={len(results)}"
            self._emit_companion_state(workspace_id, final_state, detail)

        return results
