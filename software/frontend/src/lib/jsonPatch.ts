import type { JsonPatchOp } from "../types/domain";

function decodePointerSegment(seg: string): string {
  return seg.replace(/~1/g, "/").replace(/~0/g, "~");
}

function deepClone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

/**
 * Deterministically apply RFC 6902 JSON Patch operations (`add`, `remove`, `replace`)
 * emitted by the backend CommandBus (`compute_json_patch`).
 */
export function applyJsonPatch<T>(target: T, ops: readonly JsonPatchOp[]): T {
  const root = deepClone(target) as Record<string, unknown>;

  for (const op of ops) {
    if (!op.path.startsWith("/")) {
      continue;
    }
    const segments = op.path.slice(1).split("/").map(decodePointerSegment);
    if (segments.length === 0) {
      continue;
    }

    let cursor: Record<string, unknown> = root;
    for (let i = 0; i < segments.length - 1; i += 1) {
      const key = segments[i];
      const next = cursor[key];
      if (typeof next !== "object" || next === null || Array.isArray(next)) {
        cursor[key] = {};
      }
      cursor = cursor[key] as Record<string, unknown>;
    }

    const leaf = segments[segments.length - 1];
    if (op.op === "remove") {
      delete cursor[leaf];
    } else if (op.op === "add" || op.op === "replace") {
      cursor[leaf] = deepClone(op.value);
    }
  }

  return root as T;
}
