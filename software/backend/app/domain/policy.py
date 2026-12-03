from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from backend.app.domain.models import CapabilityGroup, CommandEnvelope, PermissionMode

_MODE_RANK: dict[PermissionMode, int] = {
    PermissionMode.READ_ONLY: 0,
    PermissionMode.APPROVE_EDITS: 1,
    PermissionMode.AUTO_PILOT: 2,
}

COMMAND_CAPABILITY_MAP: dict[str, CapabilityGroup] = {
    # workspace.read
    "fs.list": CapabilityGroup.WORKSPACE_READ,
    "fs.read": CapabilityGroup.WORKSPACE_READ,
    "timeline.list": CapabilityGroup.WORKSPACE_READ,
    "compiler.logs": CapabilityGroup.WORKSPACE_READ,
    # library.read
    "library.search": CapabilityGroup.LIBRARY_READ,
    "graph.query": CapabilityGroup.LIBRARY_READ,
    "pdf.read_page": CapabilityGroup.LIBRARY_READ,
    # files.write
    "fs.create": CapabilityGroup.FILES_WRITE,
    "files.edit": CapabilityGroup.FILES_WRITE,
    "fs.rename": CapabilityGroup.FILES_WRITE,
    "bib.normalize": CapabilityGroup.FILES_WRITE,
    "library.add": CapabilityGroup.FILES_WRITE,
    # timeline.write
    "timeline.add": CapabilityGroup.TIMELINE_WRITE,
    "timeline.rename": CapabilityGroup.TIMELINE_WRITE,
    "timeline.reorder": CapabilityGroup.TIMELINE_WRITE,
    # ui.theme_settings
    "theme.set": CapabilityGroup.UI_THEME_SETTINGS,
    "companion.set_character": CapabilityGroup.UI_THEME_SETTINGS,
    "ui.layout": CapabilityGroup.UI_THEME_SETTINGS,
    # compiler.run
    "compiler.build_partial": CapabilityGroup.COMPILER_RUN,
    "compiler.build_full": CapabilityGroup.COMPILER_RUN,
    # workspace.delete
    "fs.delete": CapabilityGroup.WORKSPACE_DELETE,
    "timeline.remove": CapabilityGroup.WORKSPACE_DELETE,
    "library.remove": CapabilityGroup.WORKSPACE_DELETE,
}

_READ_GROUPS: frozenset[CapabilityGroup] = frozenset(
    {
        CapabilityGroup.WORKSPACE_READ,
        CapabilityGroup.LIBRARY_READ,
    }
)

_DIFF_GROUPS: frozenset[CapabilityGroup] = frozenset(
    {
        CapabilityGroup.FILES_WRITE,
        CapabilityGroup.TIMELINE_WRITE,
    }
)

_CHECKPOINT_GROUPS: frozenset[CapabilityGroup] = frozenset(
    {
        CapabilityGroup.FILES_WRITE,
        CapabilityGroup.TIMELINE_WRITE,
        CapabilityGroup.UI_THEME_SETTINGS,
        CapabilityGroup.WORKSPACE_DELETE,
    }
)


def strictest_mode(
    workspace_mode: PermissionMode,
    declared_mode: PermissionMode,
) -> PermissionMode:
    """Return the stricter of workspace_mode and declared_mode."""
    if _MODE_RANK[workspace_mode] <= _MODE_RANK[declared_mode]:
        return workspace_mode
    return declared_mode


class PolicyVerdict(BaseModel):
    model_config = ConfigDict(frozen=True)

    decision: Literal["allow", "require_approval", "deny"]
    capability_group: CapabilityGroup | None
    effective_mode: PermissionMode
    requires_checkpoint: bool = False
    requires_diff: bool = False
    reason: str


class PolicyGate:
    """Deterministic 7 Capability Groups x 3 Permission Modes policy evaluator."""

    def evaluate(
        self,
        envelope: CommandEnvelope,
        workspace_mode: PermissionMode,
        *,
        explicit_delete_confirmed: bool = False,
    ) -> PolicyVerdict:
        effective_mode = strictest_mode(workspace_mode, envelope.declared_mode)
        group = COMMAND_CAPABILITY_MAP.get(envelope.command)

        if group is None:
            return PolicyVerdict(
                decision="deny",
                capability_group=None,
                effective_mode=effective_mode,
                reason=f"Unknown command rejected fail-closed: {envelope.command!r}.",
            )

        if group not in envelope.declared_groups:
            return PolicyVerdict(
                decision="deny",
                capability_group=group,
                effective_mode=effective_mode,
                reason=(
                    f"Command {envelope.command!r} requires capability group "
                    f"{group.value!r}, which was not declared."
                ),
            )

        if group in _READ_GROUPS:
            return PolicyVerdict(
                decision="allow",
                capability_group=group,
                effective_mode=effective_mode,
                requires_checkpoint=False,
                requires_diff=False,
                reason=f"Read capability {group.value!r} allowed under {effective_mode.value!r}.",
            )

        if effective_mode == PermissionMode.READ_ONLY:
            return PolicyVerdict(
                decision="deny",
                capability_group=group,
                effective_mode=effective_mode,
                reason=(
                    f"Mutating capability {group.value!r} denied under effective mode "
                    f"{effective_mode.value!r}."
                ),
            )

        requires_checkpoint = group in _CHECKPOINT_GROUPS
        requires_diff = group in _DIFF_GROUPS and effective_mode == PermissionMode.APPROVE_EDITS

        if group == CapabilityGroup.WORKSPACE_DELETE:
            if explicit_delete_confirmed:
                return PolicyVerdict(
                    decision="allow",
                    capability_group=group,
                    effective_mode=effective_mode,
                    requires_checkpoint=True,
                    requires_diff=False,
                    reason="Destructive command allowed with explicit human confirmation.",
                )
            return PolicyVerdict(
                decision="require_approval",
                capability_group=group,
                effective_mode=effective_mode,
                requires_checkpoint=True,
                requires_diff=False,
                reason="Destructive command always requires explicit confirmation and checkpoint.",
            )

        if effective_mode == PermissionMode.APPROVE_EDITS:
            return PolicyVerdict(
                decision="require_approval",
                capability_group=group,
                effective_mode=effective_mode,
                requires_checkpoint=requires_checkpoint,
                requires_diff=requires_diff,
                reason=(
                    f"Capability {group.value!r} requires approval under "
                    f"{effective_mode.value!r}."
                ),
            )

        return PolicyVerdict(
            decision="allow",
            capability_group=group,
            effective_mode=effective_mode,
            requires_checkpoint=requires_checkpoint,
            requires_diff=False,
            reason=f"Capability {group.value!r} allowed under {effective_mode.value!r}.",
        )
