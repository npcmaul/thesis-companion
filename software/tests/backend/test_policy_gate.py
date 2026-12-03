from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from backend.app.domain.models import CapabilityGroup, CommandEnvelope, PermissionMode
from backend.app.domain.policy import COMMAND_CAPABILITY_MAP, PolicyGate, strictest_mode


def _env(
    command: str,
    mode: PermissionMode,
    groups: list[CapabilityGroup],
    actor: str = "agent",
) -> CommandEnvelope:
    return CommandEnvelope(
        command_id="cmd_1",
        workspace_id="ws_1",
        actor=actor,  # type: ignore[arg-type]
        session_id="sess_1",
        declared_mode=mode,
        declared_groups=groups,
        command=command,
        payload={},
        rationale="test",
    )


def test_read_only_denies_all_writes_and_escalated_declared_mode() -> None:
    gate = PolicyGate()
    verdict = gate.evaluate(
        _env("files.edit", PermissionMode.AUTO_PILOT, [CapabilityGroup.FILES_WRITE]),
        workspace_mode=PermissionMode.READ_ONLY,
    )
    assert verdict.decision == "deny"
    assert verdict.effective_mode == PermissionMode.READ_ONLY
    assert verdict.capability_group == CapabilityGroup.FILES_WRITE


def test_strictest_mode_also_respects_stricter_declared_mode() -> None:
    gate = PolicyGate()
    # Workspace is auto_pilot, but caller explicitly constrained envelope to read_only
    verdict = gate.evaluate(
        _env("files.edit", PermissionMode.READ_ONLY, [CapabilityGroup.FILES_WRITE]),
        workspace_mode=PermissionMode.AUTO_PILOT,
    )
    assert verdict.decision == "deny"
    assert verdict.effective_mode == PermissionMode.READ_ONLY

    # Workspace is auto_pilot, envelope declared approve_edits -> must pause for approval
    verdict2 = gate.evaluate(
        _env("files.edit", PermissionMode.APPROVE_EDITS, [CapabilityGroup.FILES_WRITE]),
        workspace_mode=PermissionMode.AUTO_PILOT,
    )
    assert verdict2.decision == "require_approval"
    assert verdict2.effective_mode == PermissionMode.APPROVE_EDITS
    assert verdict2.requires_diff is True


def test_undeclared_capability_group_is_denied() -> None:
    gate = PolicyGate()
    verdict = gate.evaluate(
        _env("files.edit", PermissionMode.AUTO_PILOT, [CapabilityGroup.WORKSPACE_READ]),
        workspace_mode=PermissionMode.AUTO_PILOT,
    )
    assert verdict.decision == "deny"
    assert verdict.capability_group == CapabilityGroup.FILES_WRITE


def test_unknown_command_fails_closed() -> None:
    gate = PolicyGate()
    verdict = gate.evaluate(
        _env("shell.exec", PermissionMode.AUTO_PILOT, list(CapabilityGroup)),
        workspace_mode=PermissionMode.AUTO_PILOT,
    )
    assert verdict.decision == "deny"
    assert verdict.capability_group is None


def test_approve_edits_pauses_writes_and_allows_reads() -> None:
    gate = PolicyGate()
    read_v = gate.evaluate(
        _env("fs.list", PermissionMode.APPROVE_EDITS, [CapabilityGroup.WORKSPACE_READ]),
        workspace_mode=PermissionMode.APPROVE_EDITS,
    )
    assert read_v.decision == "allow"
    assert read_v.requires_checkpoint is False

    write_v = gate.evaluate(
        _env("timeline.reorder", PermissionMode.APPROVE_EDITS, [CapabilityGroup.TIMELINE_WRITE]),
        workspace_mode=PermissionMode.APPROVE_EDITS,
    )
    assert write_v.decision == "require_approval"
    assert write_v.requires_diff is True
    assert write_v.requires_checkpoint is True


def test_delete_requires_approval_even_in_auto_pilot_unless_explicitly_confirmed() -> None:
    gate = PolicyGate()
    unconfirmed = gate.evaluate(
        _env("fs.delete", PermissionMode.AUTO_PILOT, [CapabilityGroup.WORKSPACE_DELETE]),
        workspace_mode=PermissionMode.AUTO_PILOT,
    )
    assert unconfirmed.decision == "require_approval"
    assert unconfirmed.requires_checkpoint is True

    confirmed = gate.evaluate(
        _env("fs.delete", PermissionMode.AUTO_PILOT, [CapabilityGroup.WORKSPACE_DELETE]),
        workspace_mode=PermissionMode.AUTO_PILOT,
        explicit_delete_confirmed=True,
    )
    assert confirmed.decision == "allow"
    assert confirmed.requires_checkpoint is True

    # Even explicit_delete_confirmed=True MUST NOT bypass read_only!
    still_denied = gate.evaluate(
        _env("fs.delete", PermissionMode.AUTO_PILOT, [CapabilityGroup.WORKSPACE_DELETE]),
        workspace_mode=PermissionMode.READ_ONLY,
        explicit_delete_confirmed=True,
    )
    assert still_denied.decision == "deny"


@pytest.mark.parametrize(
    ("command", "mode", "expected_decision", "expected_checkpoint", "expected_diff"),
    [
        # workspace.read & library.read -> ALLOW across all 3 modes
        ("fs.list", PermissionMode.READ_ONLY, "allow", False, False),
        ("fs.list", PermissionMode.APPROVE_EDITS, "allow", False, False),
        ("fs.list", PermissionMode.AUTO_PILOT, "allow", False, False),
        ("library.search", PermissionMode.READ_ONLY, "allow", False, False),
        ("library.search", PermissionMode.APPROVE_EDITS, "allow", False, False),
        ("library.search", PermissionMode.AUTO_PILOT, "allow", False, False),
        # files.write & timeline.write
        ("files.edit", PermissionMode.READ_ONLY, "deny", False, False),
        ("files.edit", PermissionMode.APPROVE_EDITS, "require_approval", True, True),
        ("files.edit", PermissionMode.AUTO_PILOT, "allow", True, False),
        ("timeline.reorder", PermissionMode.READ_ONLY, "deny", False, False),
        ("timeline.reorder", PermissionMode.APPROVE_EDITS, "require_approval", True, True),
        ("timeline.reorder", PermissionMode.AUTO_PILOT, "allow", True, False),
        # ui.theme_settings & compiler.run
        ("theme.set", PermissionMode.READ_ONLY, "deny", False, False),
        ("theme.set", PermissionMode.APPROVE_EDITS, "require_approval", True, False),
        ("theme.set", PermissionMode.AUTO_PILOT, "allow", True, False),
        ("compiler.build_partial", PermissionMode.READ_ONLY, "deny", False, False),
        ("compiler.build_partial", PermissionMode.APPROVE_EDITS, "require_approval", False, False),
        ("compiler.build_partial", PermissionMode.AUTO_PILOT, "allow", False, False),
        # workspace.delete
        ("fs.delete", PermissionMode.READ_ONLY, "deny", False, False),
        ("fs.delete", PermissionMode.APPROVE_EDITS, "require_approval", True, False),
        ("fs.delete", PermissionMode.AUTO_PILOT, "require_approval", True, False),
    ],
)
def test_complete_7x3_policy_matrix(
    command: str,
    mode: PermissionMode,
    expected_decision: str,
    expected_checkpoint: bool,
    expected_diff: bool,
) -> None:
    gate = PolicyGate()
    group = COMMAND_CAPABILITY_MAP[command]
    verdict = gate.evaluate(_env(command, mode, [group]), workspace_mode=mode)
    assert verdict.decision == expected_decision
    assert verdict.requires_checkpoint is expected_checkpoint
    assert verdict.requires_diff is expected_diff


@given(
    ws_mode=st.sampled_from(list(PermissionMode)),
    declared_mode=st.sampled_from(list(PermissionMode)),
    command=st.sampled_from(sorted(COMMAND_CAPABILITY_MAP.keys())),
)
def test_property_strictest_mode_and_read_only_safety(
    ws_mode: PermissionMode,
    declared_mode: PermissionMode,
    command: str,
) -> None:
    gate = PolicyGate()
    group = COMMAND_CAPABILITY_MAP[command]
    effective = strictest_mode(ws_mode, declared_mode)
    verdict = gate.evaluate(_env(command, declared_mode, [group]), workspace_mode=ws_mode)
    assert verdict.effective_mode == effective

    if effective == PermissionMode.READ_ONLY and group not in {
        CapabilityGroup.WORKSPACE_READ,
        CapabilityGroup.LIBRARY_READ,
    }:
        assert verdict.decision == "deny"

    if group == CapabilityGroup.WORKSPACE_DELETE:
        assert verdict.decision != "allow"
