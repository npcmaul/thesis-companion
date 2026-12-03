import { describe, expect, it } from "vitest";
import { applyJsonPatch } from "../lib/jsonPatch";

describe("applyJsonPatch (RFC 6902)", () => {
  it("applies nested add, replace, and remove without mutating original state", () => {
    const initial = {
      title: "Draft 1",
      files: {
        f1: { path: "chapters/01_intro.tex", content: "old" },
        f2: { path: "chapters/02_old.tex", content: "bye" },
      },
      timeline: [{ id: "t1", position: 0 }],
    };

    const next = applyJsonPatch(initial, [
      { op: "replace", path: "/files/f1/content", value: "updated \\cite{santoso2025}" },
      { op: "remove", path: "/files/f2" },
      { op: "add", path: "/files/f3", value: { path: "main.tex", content: "\\include{chapters/01_intro}" } },
      { op: "replace", path: "/timeline", value: [{ id: "t1", position: 0 }, { id: "t2", position: 1 }] },
    ]);

    expect(initial.files.f1.content).toBe("old");
    expect(initial.files.f2).toBeDefined();
    expect(next.files.f1.content).toBe("updated \\cite{santoso2025}");
    expect("f2" in next.files).toBe(false);
    expect((next.files as Record<string, { path: string }>).f3.path).toBe("main.tex");
    expect(next.timeline).toHaveLength(2);
  });

  it("decodes ~0 and ~1 pointer escapes properly", () => {
    const state: Record<string, Record<string, string>> = { meta: {} };
    const next = applyJsonPatch(state, [
      { op: "add", path: "/meta/a~1b~0c", value: "escaped-ok" },
    ]);
    expect(next.meta["a/b~c"]).toBe("escaped-ok");
  });
});
