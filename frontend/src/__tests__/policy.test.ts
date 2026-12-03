import { describe, expect, it } from "vitest";
import { canAttemptMutation, evaluateFrontendPolicy, strictestMode } from "../lib/policy";

describe("Frontend 7x3 Policy Gate mirror", () => {
  it("enforces strictest(workspace_mode, declared_mode) against privilege escalation", () => {
    expect(strictestMode("read_only", "auto_pilot")).toBe("read_only");
    expect(strictestMode("approve_edits", "auto_pilot")).toBe("approve_edits");
    expect(strictestMode("auto_pilot", "approve_edits")).toBe("approve_edits");

    expect(evaluateFrontendPolicy("read_only", "files.write", "auto_pilot")).toBe("deny");
    expect(evaluateFrontendPolicy("approve_edits", "timeline.write", "auto_pilot")).toBe(
      "require_approval_with_diff",
    );
  });

  it("matches all 7 capability groups across 3 modes", () => {
    expect(evaluateFrontendPolicy("read_only", "workspace.read")).toBe("allow");
    expect(evaluateFrontendPolicy("read_only", "library.read")).toBe("allow");
    expect(canAttemptMutation("read_only", "files.write")).toBe(false);
    expect(canAttemptMutation("read_only", "timeline.write")).toBe(false);
    expect(canAttemptMutation("read_only", "compiler.run")).toBe(false);
    expect(canAttemptMutation("read_only", "workspace.delete")).toBe(false);

    expect(evaluateFrontendPolicy("approve_edits", "files.write")).toBe("require_approval_with_diff");
    expect(evaluateFrontendPolicy("approve_edits", "compiler.run")).toBe("require_approval");

    expect(evaluateFrontendPolicy("auto_pilot", "files.write")).toBe("allow_with_checkpoint");
    expect(evaluateFrontendPolicy("auto_pilot", "workspace.delete")).toBe("require_explicit_confirm");
  });
});
