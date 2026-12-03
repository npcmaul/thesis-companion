import type { CapabilityGroup, PermissionMode } from "../types/domain";

export type FrontendPolicyOutcome =
  | "allow"
  | "allow_with_checkpoint"
  | "require_approval"
  | "require_approval_with_diff"
  | "require_explicit_confirm"
  | "deny";

const MODE_RANK: Record<PermissionMode, number> = {
  read_only: 0,
  approve_edits: 1,
  auto_pilot: 2,
};

export function strictestMode(a: PermissionMode, b: PermissionMode): PermissionMode {
  return MODE_RANK[a] <= MODE_RANK[b] ? a : b;
}

const MATRIX: Record<CapabilityGroup, Record<PermissionMode, FrontendPolicyOutcome>> = {
  "workspace.read": {
    read_only: "allow",
    approve_edits: "allow",
    auto_pilot: "allow",
  },
  "library.read": {
    read_only: "allow",
    approve_edits: "allow",
    auto_pilot: "allow",
  },
  "files.write": {
    read_only: "deny",
    approve_edits: "require_approval_with_diff",
    auto_pilot: "allow_with_checkpoint",
  },
  "timeline.write": {
    read_only: "deny",
    approve_edits: "require_approval_with_diff",
    auto_pilot: "allow_with_checkpoint",
  },
  "ui.theme_settings": {
    read_only: "deny",
    approve_edits: "require_approval",
    auto_pilot: "allow",
  },
  "compiler.run": {
    read_only: "deny",
    approve_edits: "require_approval",
    auto_pilot: "allow",
  },
  "workspace.delete": {
    read_only: "deny",
    approve_edits: "require_approval_with_diff",
    auto_pilot: "require_explicit_confirm",
  },
};

export function evaluateFrontendPolicy(
  workspaceMode: PermissionMode,
  group: CapabilityGroup,
  declaredMode?: PermissionMode,
): FrontendPolicyOutcome {
  const effective = declaredMode ? strictestMode(workspaceMode, declaredMode) : workspaceMode;
  return MATRIX[group][effective];
}

export function canAttemptMutation(
  workspaceMode: PermissionMode,
  group: CapabilityGroup,
): boolean {
  return evaluateFrontendPolicy(workspaceMode, group) !== "deny";
}

export function modeLabel(mode: PermissionMode): string {
  switch (mode) {
    case "read_only":
      return "Read-Only";
    case "approve_edits":
      return "Approve Edits";
    case "auto_pilot":
      return "Auto-Pilot";
  }
}
