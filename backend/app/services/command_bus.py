from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from backend.app.adapters.repository import WorkspaceRepository
from backend.app.domain.models import (
    AgUiEvent,
    AuditEntry,
    CapabilityGroup,
    CommandDecision,
    CommandEnvelope,
    CommandResult,
    InvalidPathError,
    PendingApproval,
    PermissionMode,
    TimelineItem,
    WorkspaceFile,
    WorkspaceState,
    validate_relative_path,
)
from backend.app.domain.policy import PolicyGate, PolicyVerdict
from backend.app.services.auto_dafpus import normalize_and_deduplicate_library
from backend.app.services.timeline_latex import (
    render_partial_includeonly,
    sync_main_tex,
    validate_reorder_ids,
)

__all__ = ["ApprovalStateError", "CommandBus", "InvalidPathError", "compute_json_patch"]


class ApprovalStateError(ValueError):
    """Raised when resolving a missing or already-consumed approval token (HTTP 409)."""


def _escape_pointer(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def compute_json_patch(
    before: dict[str, Any],
    after: dict[str, Any],
    prefix: str = "",
) -> list[dict[str, Any]]:
    """Compute a deterministic RFC 6902 JSON Patch between two JSON-serializable dicts."""
    ops: list[dict[str, Any]] = []
    all_keys = sorted(set(before.keys()) | set(after.keys()))
    for key in all_keys:
        path = f"{prefix}/{_escape_pointer(str(key))}"
        in_before = key in before
        in_after = key in after
        if in_before and not in_after:
            ops.append({"op": "remove", "path": path})
        elif not in_before and in_after:
            ops.append({"op": "add", "path": path, "value": after[key]})
        else:
            old_val = before[key]
            new_val = after[key]
            if old_val == new_val:
                continue
            if isinstance(old_val, dict) and isinstance(new_val, dict):
                ops.extend(compute_json_patch(old_val, new_val, prefix=path))
            else:
                ops.append({"op": "replace", "path": path, "value": new_val})
    return ops


class CommandBus:
    """Single deterministic entry point for all human and agent workspace commands."""

    def __init__(
        self,
        repo: WorkspaceRepository,
        policy_gate: PolicyGate | None = None,
        event_sink: Callable[[AgUiEvent], None] | None = None,
    ) -> None:
        self._repo = repo
        self._policy = policy_gate or PolicyGate()
        self._event_sink = event_sink

    def _emit(
        self,
        workspace_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        if self._event_sink is None:
            return
        self._event_sink(
            AgUiEvent(
                event_id=f"ev_{uuid4().hex[:12]}",
                workspace_id=workspace_id,
                event_type=event_type,  # type: ignore[arg-type]
                payload=payload,
            )
        )

    def _record_audit(
        self,
        *,
        user_id: str,
        envelope: CommandEnvelope,
        capability_group: CapabilityGroup | None,
        effective_mode: PermissionMode,
        decision: CommandDecision,
        reason: str,
        checkpoint_id: str | None = None,
        approval_id: str | None = None,
    ) -> None:
        entry = AuditEntry(
            id=f"aud_{uuid4().hex[:12]}",
            workspace_id=envelope.workspace_id,
            user_id=user_id,
            actor=envelope.actor,
            command_id=envelope.command_id,
            command=envelope.command,
            capability_group=capability_group,
            effective_mode=effective_mode,
            decision=decision,
            reason=reason,
            checkpoint_id=checkpoint_id,
            approval_id=approval_id,
        )
        self._repo.append_audit(user_id, entry)

    def _validate_command_payload(self, ws: WorkspaceState, envelope: CommandEnvelope) -> None:
        cmd = envelope.command
        payload = envelope.payload
        if cmd == "fs.create":
            raw_path = payload.get("path")
            if not isinstance(raw_path, str):
                raise InvalidPathError("fs.create requires a string 'path'.")
            validate_relative_path(raw_path)
        elif cmd == "fs.rename":
            new_path = payload.get("new_path")
            if not isinstance(new_path, str):
                raise InvalidPathError("fs.rename requires a string 'new_path'.")
            validate_relative_path(new_path)
        elif cmd == "fs.read" and "path" in payload:
            raw_path = payload.get("path")
            if not isinstance(raw_path, str):
                raise InvalidPathError("fs.read 'path' must be a string.")
            validate_relative_path(raw_path)
        elif cmd == "timeline.reorder":
            ordered_ids = payload.get("ordered_ids")
            if not isinstance(ordered_ids, list):
                raise ValueError("timeline.reorder requires list 'ordered_ids'.")
            validate_reorder_ids([item.id for item in ws.timeline], ordered_ids)

    def _build_diff_preview(
        self,
        ws: WorkspaceState,
        envelope: CommandEnvelope,
    ) -> dict[str, Any]:
        return {
            "command": envelope.command,
            "workspace_id": ws.id,
            "payload": dict(envelope.payload),
            "rationale": envelope.rationale,
        }

    def execute(
        self,
        user_id: str,
        envelope: CommandEnvelope,
        *,
        explicit_delete_confirmed: bool = False,
    ) -> CommandResult:
        # 1. Tenant isolation check (raises TenantAccessError on cross-tenant / missing)
        ws = self._repo.get_workspace(user_id, envelope.workspace_id)

        # 2. Policy Gate evaluation
        verdict = self._policy.evaluate(
            envelope,
            workspace_mode=ws.permission_mode,
            explicit_delete_confirmed=explicit_delete_confirmed,
        )

        if verdict.decision == "deny":
            self._record_audit(
                user_id=user_id,
                envelope=envelope,
                capability_group=verdict.capability_group,
                effective_mode=verdict.effective_mode,
                decision=CommandDecision.DENIED,
                reason=verdict.reason,
            )
            return CommandResult(
                command_id=envelope.command_id,
                workspace_id=ws.id,
                decision=CommandDecision.DENIED,
                reason=verdict.reason,
                capability_group=verdict.capability_group,
            )

        # 3. Validate payload paths & invariants BEFORE queuing approvals or mutating state
        self._validate_command_payload(ws, envelope)

        if verdict.decision == "require_approval":
            assert verdict.capability_group is not None
            approval_id = f"apr_{uuid4().hex[:12]}"
            diff_preview = self._build_diff_preview(ws, envelope)
            pending = PendingApproval(
                approval_id=approval_id,
                workspace_id=ws.id,
                requested_by_user_id=user_id,
                envelope=envelope,
                capability_group=verdict.capability_group,
                effective_mode=verdict.effective_mode,
                diff_preview=diff_preview,
                status="pending",
            )
            self._repo.save_pending_approval(user_id, pending)
            self._record_audit(
                user_id=user_id,
                envelope=envelope,
                capability_group=verdict.capability_group,
                effective_mode=verdict.effective_mode,
                decision=CommandDecision.PENDING_APPROVAL,
                reason=verdict.reason,
                approval_id=approval_id,
            )
            self._emit(
                ws.id,
                "APPROVAL_REQUIRED",
                {
                    "approval_id": approval_id,
                    "command_id": envelope.command_id,
                    "command": envelope.command,
                    "capability_group": verdict.capability_group.value,
                    "diff_preview": diff_preview,
                },
            )
            return CommandResult(
                command_id=envelope.command_id,
                workspace_id=ws.id,
                decision=CommandDecision.PENDING_APPROVAL,
                reason=verdict.reason,
                capability_group=verdict.capability_group,
                approval_id=approval_id,
            )

        return self._apply_allowed(
            user_id=user_id,
            ws=ws,
            envelope=envelope,
            verdict=verdict,
            approval_id=None,
        )

    def resolve_approval(
        self,
        user_id: str,
        workspace_id: str,
        approval_id: str,
        *,
        approve: bool,
    ) -> CommandResult:
        ws = self._repo.get_workspace(user_id, workspace_id)
        pending = self._repo.get_pending_approval(user_id, workspace_id, approval_id)
        if pending is None or pending.workspace_id != workspace_id:
            raise ApprovalStateError(
                f"Approval {approval_id!r} not found in workspace {workspace_id!r}."
            )
        if pending.status != "pending":
            raise ApprovalStateError(
                f"Approval {approval_id!r} already resolved with status {pending.status!r}."
            )

        if not approve:
            rejected = pending.model_copy(update={"status": "rejected"})
            self._repo.update_pending_approval(user_id, rejected)
            self._record_audit(
                user_id=user_id,
                envelope=pending.envelope,
                capability_group=pending.capability_group,
                effective_mode=pending.effective_mode,
                decision=CommandDecision.DENIED,
                reason="Rejected by human approver.",
                approval_id=approval_id,
            )
            self._emit(
                workspace_id,
                "APPROVAL_RESOLVED",
                {"approval_id": approval_id, "approved": False},
            )
            return CommandResult(
                command_id=pending.envelope.command_id,
                workspace_id=workspace_id,
                decision=CommandDecision.DENIED,
                reason="Rejected by human approver.",
                capability_group=pending.capability_group,
                approval_id=approval_id,
            )

        # Re-evaluate against current workspace mode (catches workspace switched to READ_ONLY)
        is_delete = pending.capability_group == CapabilityGroup.WORKSPACE_DELETE
        recheck = self._policy.evaluate(
            pending.envelope,
            workspace_mode=ws.permission_mode,
            explicit_delete_confirmed=is_delete,
        )
        if recheck.decision == "deny":
            rejected = pending.model_copy(update={"status": "rejected"})
            self._repo.update_pending_approval(user_id, rejected)
            self._record_audit(
                user_id=user_id,
                envelope=pending.envelope,
                capability_group=recheck.capability_group,
                effective_mode=recheck.effective_mode,
                decision=CommandDecision.DENIED,
                reason=recheck.reason,
                approval_id=approval_id,
            )
            return CommandResult(
                command_id=pending.envelope.command_id,
                workspace_id=workspace_id,
                decision=CommandDecision.DENIED,
                reason=recheck.reason,
                capability_group=recheck.capability_group,
                approval_id=approval_id,
            )

        self._validate_command_payload(ws, pending.envelope)

        # Consume token BEFORE applying mutation to enforce strict single-use semantics
        approved_record = pending.model_copy(update={"status": "approved"})
        self._repo.update_pending_approval(user_id, approved_record)

        result = self._apply_allowed(
            user_id=user_id,
            ws=ws,
            envelope=pending.envelope,
            verdict=recheck,
            approval_id=approval_id,
        )
        self._emit(
            workspace_id,
            "APPROVAL_RESOLVED",
            {
                "approval_id": approval_id,
                "approved": True,
                "checkpoint_id": result.checkpoint_id,
            },
        )
        return result

    def undo_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> WorkspaceState:
        before = self._repo.get_workspace(user_id, workspace_id)
        restored = self._repo.restore_checkpoint(user_id, workspace_id, checkpoint_id)
        delta = compute_json_patch(
            before.model_dump(mode="json"),
            restored.model_dump(mode="json"),
        )
        undo_entry = AuditEntry(
            id=f"aud_{uuid4().hex[:12]}",
            workspace_id=workspace_id,
            user_id=user_id,
            actor="human",
            command_id=f"undo_{checkpoint_id}",
            command="checkpoint.undo",
            capability_group=CapabilityGroup.FILES_WRITE,
            effective_mode=restored.permission_mode,
            decision=CommandDecision.EXECUTED,
            reason=f"Restored workspace to checkpoint {checkpoint_id}.",
            checkpoint_id=checkpoint_id,
        )
        self._repo.append_audit(user_id, undo_entry)
        if delta:
            self._emit(
                workspace_id,
                "STATE_DELTA",
                {"command_id": f"undo_{checkpoint_id}", "patch": delta},
            )
        return restored

    def _apply_allowed(
        self,
        *,
        user_id: str,
        ws: WorkspaceState,
        envelope: CommandEnvelope,
        verdict: PolicyVerdict,
        approval_id: str | None,
    ) -> CommandResult:
        checkpoint_id: str | None = None
        if verdict.requires_checkpoint:
            cp = self._repo.create_checkpoint(user_id, ws.id, envelope.command_id, ws)
            checkpoint_id = cp.id

        new_state, data = self._dispatch_command(ws, envelope)

        state_delta: list[dict[str, Any]] = []
        if new_state != ws:
            state_delta = compute_json_patch(
                ws.model_dump(mode="json"),
                new_state.model_dump(mode="json"),
            )
            self._repo.save_workspace(user_id, new_state)

        self._record_audit(
            user_id=user_id,
            envelope=envelope,
            capability_group=verdict.capability_group,
            effective_mode=verdict.effective_mode,
            decision=CommandDecision.EXECUTED,
            reason=verdict.reason,
            checkpoint_id=checkpoint_id,
            approval_id=approval_id,
        )

        if state_delta:
            self._emit(
                ws.id,
                "STATE_DELTA",
                {
                    "command_id": envelope.command_id,
                    "checkpoint_id": checkpoint_id,
                    "patch": state_delta,
                },
            )

        return CommandResult(
            command_id=envelope.command_id,
            workspace_id=ws.id,
            decision=CommandDecision.EXECUTED,
            reason=verdict.reason,
            capability_group=verdict.capability_group,
            approval_id=approval_id,
            checkpoint_id=checkpoint_id,
            data=data,
            state_delta=state_delta,
        )

    def _dispatch_command(
        self,
        ws: WorkspaceState,
        envelope: CommandEnvelope,
    ) -> tuple[WorkspaceState, dict[str, Any]]:
        cmd = envelope.command
        p = envelope.payload

        # --- workspace.read ---
        if cmd == "fs.list":
            return ws, {
                "files": [
                    {"id": f.id, "path": f.path, "format_ext": f.format_ext}
                    for f in sorted(ws.files.values(), key=lambda x: x.path)
                ]
            }
        if cmd == "fs.read":
            file_id = p.get("file_id")
            if isinstance(file_id, str) and file_id in ws.files:
                f = ws.files[file_id]
                return ws, {"file": f.model_dump(mode="json")}
            req_path = p.get("path")
            if isinstance(req_path, str):
                for f in ws.files.values():
                    if f.path == req_path:
                        return ws, {"file": f.model_dump(mode="json")}
            raise KeyError("Requested file not found in workspace.")
        if cmd == "timeline.list":
            ordered = sorted(ws.timeline, key=lambda t: t.position)
            return ws, {"timeline": [t.model_dump(mode="json") for t in ordered]}
        if cmd == "compiler.logs":
            return ws, {"logs": list(ws.compiler_logs)}

        # --- library.read ---
        if cmd == "library.search":
            query = str(p.get("query", "")).lower().strip()
            matches = [
                item.model_dump(mode="json")
                for item in ws.library
                if not query
                or query in item.title.lower()
                or query in item.cite_key.lower()
                or any(query in a.lower() for a in item.authors)
            ]
            return ws, {"items": matches}
        if cmd == "graph.query":
            nodes = [{"id": item.id, "cite_key": item.cite_key} for item in ws.library]
            return ws, {"nodes": nodes, "edges": []}
        if cmd == "pdf.read_page":
            return ws, {"file_id": p.get("file_id"), "page": int(p.get("page", 1)), "text": ""}

        # --- files.write ---
        if cmd == "fs.create":
            path = validate_relative_path(str(p["path"]))
            content = str(p.get("content", ""))
            suffix = PurePosixPath(path).suffix or ".tex"
            file_id = str(p.get("file_id") or f"file_{uuid4().hex[:10]}")
            new_file = WorkspaceFile(id=file_id, path=path, format_ext=suffix, content=content)
            new_files = dict(ws.files)
            new_files[file_id] = new_file
            return ws.model_copy(update={"files": new_files}), {
                "file_id": file_id,
                "path": path,
            }
        if cmd == "files.edit":
            file_id = str(p["file_id"])
            if file_id not in ws.files:
                raise KeyError(f"File {file_id!r} not found.")
            existing = ws.files[file_id]
            updated = existing.model_copy(update={"content": str(p.get("content", ""))})
            new_files = dict(ws.files)
            new_files[file_id] = updated
            return ws.model_copy(update={"files": new_files}), {"file_id": file_id}
        if cmd == "fs.rename":
            file_id = str(p["file_id"])
            if file_id not in ws.files:
                raise KeyError(f"File {file_id!r} not found.")
            new_path = validate_relative_path(str(p["new_path"]))
            suffix = PurePosixPath(new_path).suffix or ws.files[file_id].format_ext
            updated = ws.files[file_id].model_copy(update={"path": new_path, "format_ext": suffix})
            new_files = dict(ws.files)
            new_files[file_id] = updated
            return ws.model_copy(update={"files": new_files}), {
                "file_id": file_id,
                "path": new_path,
            }
        if cmd == "bib.normalize":
            cleaned = normalize_and_deduplicate_library(ws.library)
            return ws.model_copy(update={"library": cleaned}), {
                "normalized_count": len(cleaned),
                "cite_keys": [item.cite_key for item in cleaned],
            }

        # --- timeline.write ---
        if cmd == "timeline.add":
            item_id = str(p.get("item_id") or f"tl_{uuid4().hex[:10]}")
            if any(item.id == item_id for item in ws.timeline):
                raise ValueError(f"Duplicate timeline item id: {item_id!r}.")
            new_item = TimelineItem(
                id=item_id,
                title=str(p["title"]),
                position=len(ws.timeline),
                linked_file_id=p.get("linked_file_id"),
                kind=p.get("kind", "manuscript"),
                include_in_latex=bool(p.get("include_in_latex", True)),
            )
            next_ws = ws.model_copy(update={"timeline": [*ws.timeline, new_item]})
            synced_ws, includes = sync_main_tex(next_ws)
            return synced_ws, {"item_id": item_id, "latex_includes": includes}
        if cmd == "timeline.rename":
            item_id = str(p["item_id"])
            new_title = str(p["title"])
            found = False
            updated_items: list[TimelineItem] = []
            for item in ws.timeline:
                if item.id == item_id:
                    updated_items.append(item.model_copy(update={"title": new_title}))
                    found = True
                else:
                    updated_items.append(item)
            if not found:
                raise KeyError(f"Timeline item {item_id!r} not found.")
            return ws.model_copy(update={"timeline": updated_items}), {"item_id": item_id}
        if cmd == "timeline.reorder":
            ordered_ids = validate_reorder_ids(
                [item.id for item in ws.timeline],
                list(p["ordered_ids"]),
            )
            by_id = {item.id: item for item in ws.timeline}
            reordered = [
                by_id[tid].model_copy(update={"position": idx})
                for idx, tid in enumerate(ordered_ids)
            ]
            next_ws = ws.model_copy(update={"timeline": reordered})
            synced_ws, includes = sync_main_tex(next_ws)
            return synced_ws, {"ordered_ids": ordered_ids, "latex_includes": includes}

        # --- ui.theme_settings ---
        if cmd == "theme.set":
            theme = str(p["theme"]).strip()
            if not theme:
                raise ValueError("theme must be non-empty.")
            return ws.model_copy(update={"active_theme": theme}), {"active_theme": theme}
        if cmd == "companion.set_character":
            char = str(p["character"]).strip()
            if not char:
                raise ValueError("character must be non-empty.")
            return ws.model_copy(update={"companion_character": char}), {
                "companion_character": char
            }
        if cmd == "ui.layout":
            layout = dict(p.get("layout", {}))
            merged = {**ws.ui_layout, **layout}
            return ws.model_copy(update={"ui_layout": merged}), {"ui_layout": merged}

        # --- compiler.run ---
        if cmd == "compiler.build_partial":
            target = str(p["target_item_id"])
            includeonly = render_partial_includeonly(target, ws.timeline, ws.files)
            log_line = f"[{cmd}] deterministic dry-run {includeonly}"
            return ws.model_copy(update={"compiler_logs": [*ws.compiler_logs, log_line]}), {
                "status": "ok",
                "includeonly": includeonly,
                "log": log_line,
            }
        if cmd == "compiler.build_full":
            log_line = f"[{cmd}] deterministic dry-run target=all"
            return ws.model_copy(update={"compiler_logs": [*ws.compiler_logs, log_line]}), {
                "status": "ok",
                "log": log_line,
            }

        # --- workspace.delete ---
        if cmd == "fs.delete":
            file_id = str(p["file_id"])
            if file_id not in ws.files:
                raise KeyError(f"File {file_id!r} not found.")
            new_files = {k: v for k, v in ws.files.items() if k != file_id}
            return ws.model_copy(update={"files": new_files}), {"deleted_file_id": file_id}
        if cmd == "timeline.remove":
            item_id = str(p["item_id"])
            remaining = [item for item in ws.timeline if item.id != item_id]
            if len(remaining) == len(ws.timeline):
                raise KeyError(f"Timeline item {item_id!r} not found.")
            reindexed = [
                item.model_copy(update={"position": idx}) for idx, item in enumerate(remaining)
            ]
            next_ws = ws.model_copy(update={"timeline": reindexed})
            synced_ws, includes = sync_main_tex(next_ws)
            return synced_ws, {"removed_item_id": item_id, "latex_includes": includes}
        if cmd == "library.remove":
            lib_id = str(p["library_item_id"])
            remaining_lib = [item for item in ws.library if item.id != lib_id]
            if len(remaining_lib) == len(ws.library):
                raise KeyError(f"Library item {lib_id!r} not found.")
            return ws.model_copy(update={"library": remaining_lib}), {
                "removed_library_item_id": lib_id
            }

        raise ValueError(f"Unhandled command: {cmd!r}")
