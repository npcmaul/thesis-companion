from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any
from uuid import uuid4

from backend.app.adapters.compiler import (
    CompilerAdapter,
    CompilerEngine,
    CompileRequest,
)
from backend.app.adapters.repository import ApprovalStateError, WorkspaceRepository
from backend.app.domain.models import (
    AgUiEvent,
    AuditEntry,
    CapabilityGroup,
    CommandDecision,
    CommandEnvelope,
    CommandResult,
    InvalidPathError,
    LibraryItem,
    PendingApproval,
    PermissionMode,
    ResourceNotFoundError,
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

__all__ = [
    "ApprovalStateError",
    "CommandBus",
    "InvalidPathError",
    "ReadOnlyWorkspaceError",
    "ResourceNotFoundError",
    "compute_json_patch",
]


class ReadOnlyWorkspaceError(PermissionError):
    """Raised when a mutating operation (such as undo) targets a READ_ONLY workspace."""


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


def _require_str(payload: dict[str, Any], key: str, *, allow_empty: bool = False) -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        raise ValueError(f"Payload field {key!r} must be a string.")
    if not allow_empty and not value.strip():
        raise ValueError(f"Payload field {key!r} must be non-empty.")
    return value


def _optional_str(payload: dict[str, Any], key: str, default: str = "") -> str:
    value = payload.get(key)
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(f"Payload field {key!r} must be a string.")
    return value


def _require_int(payload: dict[str, Any], key: str, default: int | None = None) -> int:
    if key not in payload:
        if default is not None:
            return default
        raise ValueError(f"Payload field {key!r} is required.")
    val = payload[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Payload field {key!r} must be an integer.")
    return val


class CommandBus:
    """Single deterministic entry point for all human and agent workspace commands."""

    def __init__(
        self,
        repo: WorkspaceRepository,
        policy_gate: PolicyGate | None = None,
        event_sink: Callable[[AgUiEvent], None] | None = None,
        compiler: CompilerAdapter | None = None,
    ) -> None:
        self._repo = repo
        self._policy = policy_gate or PolicyGate()
        self._event_sink = event_sink
        self._compiler = compiler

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

    def _is_live_compile(self, envelope: CommandEnvelope) -> bool:
        return self._compiler is not None and envelope.command in {
            "compiler.build_partial",
            "compiler.build_full",
        }

    def execute(
        self,
        user_id: str,
        envelope: CommandEnvelope,
        *,
        explicit_delete_confirmed: bool = False,
    ) -> CommandResult:
        events_to_emit: list[tuple[str, str, dict[str, Any]]] = []
        deferred_compile: (
            tuple[WorkspaceState, CompileRequest, PolicyVerdict, dict[str, Any]] | None
        ) = None

        with self._repo.transaction():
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

            # 3. Pure dry-run validation BEFORE queuing approvals or persisting checkpoints!
            # Since WorkspaceState is immutable and _dispatch_command is pure, running it first
            # validates all 22 command payloads, paths, links, and LaTeX sync invariants atomically.
            new_state, data = self._dispatch_command(ws, envelope)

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
                events_to_emit.append(
                    (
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
                )
                result = CommandResult(
                    command_id=envelope.command_id,
                    workspace_id=ws.id,
                    decision=CommandDecision.PENDING_APPROVAL,
                    reason=verdict.reason,
                    capability_group=verdict.capability_group,
                    approval_id=approval_id,
                )
            elif self._is_live_compile(envelope):
                # Release DB transaction before running slow Docker compiler subprocess
                req = self._build_compile_request(envelope)
                deferred_compile = (ws, req, verdict, data)
            else:
                result = self._commit_allowed(
                    user_id=user_id,
                    ws=ws,
                    new_state=new_state,
                    data=data,
                    envelope=envelope,
                    verdict=verdict,
                    approval_id=None,
                    events_to_emit=events_to_emit,
                )

        if deferred_compile is not None:
            compile_ws, req, verdict, base_data = deferred_compile
            assert self._compiler is not None
            compile_res = self._compiler.compile(compile_ws, req)
            log_line = (
                f"[{envelope.command}] engine={req.engine.value} "
                f"exit={compile_res.exit_code} success={compile_res.success}"
            )
            updated_data = dict(base_data)
            updated_data["compile_result"] = compile_res.model_dump(mode="json")
            updated_data["log"] = log_line
            updated_data["status"] = "ok" if compile_res.success else "error"
            with self._repo.transaction():
                # Re-read latest workspace state so concurrent edits during compile are never lost
                latest_ws = self._repo.get_workspace(user_id, envelope.workspace_id)
                updated_ws = latest_ws.model_copy(
                    update={"compiler_logs": [*latest_ws.compiler_logs, log_line]}
                )
                result = self._commit_allowed(
                    user_id=user_id,
                    ws=latest_ws,
                    new_state=updated_ws,
                    data=updated_data,
                    envelope=envelope,
                    verdict=verdict,
                    approval_id=None,
                    events_to_emit=events_to_emit,
                )

        for ws_id, ev_type, ev_payload in events_to_emit:
            self._emit(ws_id, ev_type, ev_payload)
        return result

    def resolve_approval(
        self,
        user_id: str,
        workspace_id: str,
        approval_id: str,
        *,
        approve: bool,
    ) -> CommandResult:
        events_to_emit: list[tuple[str, str, dict[str, Any]]] = []
        deferred_compile: (
            tuple[WorkspaceState, PendingApproval, CompileRequest, PolicyVerdict, dict[str, Any]]
            | None
        ) = None

        with self._repo.transaction():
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
                events_to_emit.append(
                    (
                        workspace_id,
                        "APPROVAL_RESOLVED",
                        {"approval_id": approval_id, "approved": False},
                    )
                )
                result = CommandResult(
                    command_id=pending.envelope.command_id,
                    workspace_id=workspace_id,
                    decision=CommandDecision.DENIED,
                    reason="Rejected by human approver.",
                    capability_group=pending.capability_group,
                    approval_id=approval_id,
                )
            else:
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
                    events_to_emit.append(
                        (
                            workspace_id,
                            "APPROVAL_RESOLVED",
                            {
                                "approval_id": approval_id,
                                "approved": False,
                                "reason": recheck.reason,
                            },
                        )
                    )
                    result = CommandResult(
                        command_id=pending.envelope.command_id,
                        workspace_id=workspace_id,
                        decision=CommandDecision.DENIED,
                        reason=recheck.reason,
                        capability_group=recheck.capability_group,
                        approval_id=approval_id,
                    )
                else:
                    # Pure computation BEFORE mutating approval status or creating checkpoint
                    new_state, data = self._dispatch_command(ws, pending.envelope)
                    approved_record = pending.model_copy(update={"status": "approved"})
                    if self._is_live_compile(pending.envelope):
                        req = self._build_compile_request(pending.envelope)
                        # Atomically claim single-use approval BEFORE releasing lock for compile
                        self._repo.update_pending_approval(user_id, approved_record)
                        deferred_compile = (ws, pending, req, recheck, data)
                    else:
                        self._repo.update_pending_approval(user_id, approved_record)
                        result = self._commit_allowed(
                            user_id=user_id,
                            ws=ws,
                            new_state=new_state,
                            data=data,
                            envelope=pending.envelope,
                            verdict=recheck,
                            approval_id=approval_id,
                            events_to_emit=events_to_emit,
                        )
                        events_to_emit.append(
                            (
                                workspace_id,
                                "APPROVAL_RESOLVED",
                                {
                                    "approval_id": approval_id,
                                    "approved": True,
                                    "checkpoint_id": result.checkpoint_id,
                                },
                            )
                        )

        if deferred_compile is not None:
            compile_ws, pending, req, recheck, base_data = deferred_compile
            assert self._compiler is not None
            compile_res = self._compiler.compile(compile_ws, req)
            log_line = (
                f"[{pending.envelope.command}] engine={req.engine.value} "
                f"exit={compile_res.exit_code} success={compile_res.success}"
            )
            updated_data = dict(base_data)
            updated_data["compile_result"] = compile_res.model_dump(mode="json")
            updated_data["log"] = log_line
            updated_data["status"] = "ok" if compile_res.success else "error"
            with self._repo.transaction():
                latest_ws = self._repo.get_workspace(user_id, workspace_id)
                updated_ws = latest_ws.model_copy(
                    update={"compiler_logs": [*latest_ws.compiler_logs, log_line]}
                )
                result = self._commit_allowed(
                    user_id=user_id,
                    ws=latest_ws,
                    new_state=updated_ws,
                    data=updated_data,
                    envelope=pending.envelope,
                    verdict=recheck,
                    approval_id=approval_id,
                    events_to_emit=events_to_emit,
                )
                events_to_emit.append(
                    (
                        workspace_id,
                        "APPROVAL_RESOLVED",
                        {
                            "approval_id": approval_id,
                            "approved": True,
                            "checkpoint_id": result.checkpoint_id,
                        },
                    )
                )

        for ws_id, ev_type, ev_payload in events_to_emit:
            self._emit(ws_id, ev_type, ev_payload)
        return result

    def undo_checkpoint(
        self,
        user_id: str,
        workspace_id: str,
        checkpoint_id: str,
    ) -> WorkspaceState:
        delta: list[dict[str, Any]] = []
        with self._repo.transaction():
            before = self._repo.get_workspace(user_id, workspace_id)
            if before.permission_mode == PermissionMode.READ_ONLY:
                raise ReadOnlyWorkspaceError(
                    "Cannot undo checkpoint while workspace is locked in read_only mode."
                )
            checkpoint = self._repo.get_checkpoint(user_id, workspace_id, checkpoint_id)
            restored = self._repo.restore_checkpoint(user_id, workspace_id, checkpoint_id)
            delta = compute_json_patch(
                before.model_dump(mode="json"),
                restored.model_dump(mode="json"),
            )
            undo_group = (
                checkpoint.capability_group
                if checkpoint is not None and checkpoint.capability_group is not None
                else CapabilityGroup.FILES_WRITE
            )
            undo_entry = AuditEntry(
                id=f"aud_{uuid4().hex[:12]}",
                workspace_id=workspace_id,
                user_id=user_id,
                actor="human",
                command_id=f"undo_{checkpoint_id}",
                command="checkpoint.undo",
                capability_group=undo_group,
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

    def _commit_allowed(
        self,
        *,
        user_id: str,
        ws: WorkspaceState,
        new_state: WorkspaceState,
        data: dict[str, Any],
        envelope: CommandEnvelope,
        verdict: PolicyVerdict,
        approval_id: str | None,
        events_to_emit: list[tuple[str, str, dict[str, Any]]],
    ) -> CommandResult:
        checkpoint_id: str | None = None
        if verdict.requires_checkpoint:
            cp = self._repo.create_checkpoint(
                user_id,
                ws.id,
                envelope.command_id,
                ws,
                capability_group=verdict.capability_group,
            )
            checkpoint_id = cp.id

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
            events_to_emit.append(
                (
                    ws.id,
                    "STATE_DELTA",
                    {
                        "command_id": envelope.command_id,
                        "checkpoint_id": checkpoint_id,
                        "patch": state_delta,
                    },
                )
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

    def _build_compile_request(self, envelope: CommandEnvelope) -> CompileRequest:
        p = envelope.payload
        raw_engine = p.get("engine", CompilerEngine.TECTONIC.value)
        engine = CompilerEngine(str(raw_engine))
        default_entry = "main.typ" if engine == CompilerEngine.TYPST else "main.tex"
        raw_entry = p.get("entry_file", default_entry)
        entry_file = str(raw_entry)
        raw_target = p.get("target_item_id")
        target_item_id = str(raw_target) if raw_target is not None else None
        raw_timeout = p.get("timeout_seconds", 30)
        if isinstance(raw_timeout, bool) or not isinstance(raw_timeout, int):
            raise ValueError("Compile timeout_seconds must be an integer.")
        return CompileRequest(
            engine=engine,
            entry_file=entry_file,
            target_item_id=target_item_id,
            timeout_seconds=raw_timeout,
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
            if "file_id" in p and p["file_id"] is not None:
                file_id = _require_str(p, "file_id")
                if file_id in ws.files:
                    return ws, {"file": ws.files[file_id].model_dump(mode="json")}
                raise ResourceNotFoundError(f"File {file_id!r} not found in workspace.")
            if "path" in p and p["path"] is not None:
                req_path = validate_relative_path(_require_str(p, "path"))
                for f in ws.files.values():
                    if f.path == req_path:
                        return ws, {"file": f.model_dump(mode="json")}
                raise ResourceNotFoundError(f"File path {req_path!r} not found in workspace.")
            raise ValueError("fs.read requires 'file_id' or 'path'.")
        if cmd == "timeline.list":
            ordered = sorted(ws.timeline, key=lambda t: t.position)
            return ws, {"timeline": [t.model_dump(mode="json") for t in ordered]}
        if cmd == "compiler.logs":
            return ws, {"logs": list(ws.compiler_logs)}

        # --- library.read ---
        if cmd == "library.search":
            query = _optional_str(p, "query", "").lower().strip()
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
            file_id = _optional_str(p, "file_id", "")
            page = _require_int(p, "page", default=1)
            if page < 1:
                raise ValueError("pdf.read_page 'page' must be >= 1.")
            return ws, {"file_id": file_id or None, "page": page, "text": ""}

        # --- files.write ---
        if cmd == "fs.create":
            raw_path = p.get("path")
            if not isinstance(raw_path, str):
                raise InvalidPathError("fs.create requires a string 'path'.")
            path = validate_relative_path(raw_path)
            if any(existing.path == path for existing in ws.files.values()):
                raise ValueError(f"File already exists at path: {path!r}.")
            content = _optional_str(p, "content", "")
            raw_fid = p.get("file_id")
            if raw_fid is not None:
                file_id = _require_str(p, "file_id")
                if file_id in ws.files:
                    raise ValueError(f"Duplicate file_id rejected: {file_id!r}.")
            else:
                file_id = f"file_{uuid4().hex[:10]}"
            suffix = PurePosixPath(path).suffix or ".tex"
            new_file = WorkspaceFile(id=file_id, path=path, format_ext=suffix, content=content)
            new_files = dict(ws.files)
            new_files[file_id] = new_file
            return ws.model_copy(update={"files": new_files}), {
                "file_id": file_id,
                "path": path,
            }
        if cmd == "files.edit":
            file_id = _require_str(p, "file_id")
            if file_id not in ws.files:
                raise ResourceNotFoundError(f"File {file_id!r} not found.")
            content = _require_str(p, "content", allow_empty=True)
            updated = ws.files[file_id].model_copy(update={"content": content})
            new_files = dict(ws.files)
            new_files[file_id] = updated
            return ws.model_copy(update={"files": new_files}), {"file_id": file_id}
        if cmd == "fs.rename":
            file_id = _require_str(p, "file_id")
            if file_id not in ws.files:
                raise ResourceNotFoundError(f"File {file_id!r} not found.")
            raw_new_path = p.get("new_path")
            if not isinstance(raw_new_path, str):
                raise InvalidPathError("fs.rename requires a string 'new_path'.")
            new_path = validate_relative_path(raw_new_path)
            if any(
                fid != file_id and existing.path == new_path
                for fid, existing in ws.files.items()
            ):
                raise ValueError(f"Target path already occupied: {new_path!r}.")
            suffix = PurePosixPath(new_path).suffix or ws.files[file_id].format_ext
            updated = ws.files[file_id].model_copy(update={"path": new_path, "format_ext": suffix})
            new_files = dict(ws.files)
            new_files[file_id] = updated
            next_ws = ws.model_copy(update={"files": new_files})
            # Re-sync main.tex immediately if renamed file is linked in timeline
            if any(item.linked_file_id == file_id for item in next_ws.timeline):
                next_ws, includes = sync_main_tex(next_ws)
                return next_ws, {
                    "file_id": file_id,
                    "path": new_path,
                    "latex_includes": includes,
                }
            return next_ws, {"file_id": file_id, "path": new_path}
        if cmd == "bib.normalize":
            cleaned = normalize_and_deduplicate_library(ws.library)
            return ws.model_copy(update={"library": cleaned}), {
                "normalized_count": len(cleaned),
                "cite_keys": [item.cite_key for item in cleaned],
            }
        if cmd == "library.add":
            raw_items = p.get("items")
            if not isinstance(raw_items, list):
                raise ValueError("library.add requires a list 'items'.")
            incoming = [LibraryItem.model_validate(item) for item in raw_items]
            merged_lib = normalize_and_deduplicate_library([*ws.library, *incoming])
            return ws.model_copy(update={"library": merged_lib}), {
                "added_count": len(incoming),
                "total_library_count": len(merged_lib),
                "cite_keys": [item.cite_key for item in merged_lib],
            }

        # --- timeline.write ---
        if cmd == "timeline.add":
            raw_item_id = p.get("item_id")
            if raw_item_id is not None:
                item_id = _require_str(p, "item_id")
            else:
                item_id = f"tl_{uuid4().hex[:10]}"
            if any(item.id == item_id for item in ws.timeline):
                raise ValueError(f"Duplicate timeline item id: {item_id!r}.")
            title = _require_str(p, "title")
            linked_file_id = p.get("linked_file_id")
            if linked_file_id is not None and (
                not isinstance(linked_file_id, str) or linked_file_id not in ws.files
            ):
                raise ValueError(
                    f"linked_file_id {linked_file_id!r} does not exist in workspace."
                )
            kind = p.get("kind", "manuscript")
            if kind not in {"manuscript", "pdf", "notes", "appendix"}:
                raise ValueError(f"Invalid timeline kind: {kind!r}.")
            include_in_latex = p.get("include_in_latex", True)
            if not isinstance(include_in_latex, bool):
                raise ValueError("include_in_latex must be a boolean.")
            new_item = TimelineItem(
                id=item_id,
                title=title,
                position=len(ws.timeline),
                linked_file_id=linked_file_id,
                kind=kind,
                include_in_latex=include_in_latex,
            )
            next_ws = ws.model_copy(update={"timeline": [*ws.timeline, new_item]})
            synced_ws, includes = sync_main_tex(next_ws)
            return synced_ws, {"item_id": item_id, "latex_includes": includes}
        if cmd == "timeline.rename":
            item_id = _require_str(p, "item_id")
            new_title = _require_str(p, "title")
            found = False
            updated_items: list[TimelineItem] = []
            for item in ws.timeline:
                if item.id == item_id:
                    updated_items.append(
                        TimelineItem(
                            id=item.id,
                            title=new_title,
                            position=item.position,
                            linked_file_id=item.linked_file_id,
                            kind=item.kind,
                            include_in_latex=item.include_in_latex,
                        )
                    )
                    found = True
                else:
                    updated_items.append(item)
            if not found:
                raise ResourceNotFoundError(f"Timeline item {item_id!r} not found.")
            return ws.model_copy(update={"timeline": updated_items}), {"item_id": item_id}
        if cmd == "timeline.reorder":
            raw_ids = p.get("ordered_ids")
            if not isinstance(raw_ids, list):
                raise ValueError("timeline.reorder requires list 'ordered_ids'.")
            ordered_ids = validate_reorder_ids([item.id for item in ws.timeline], raw_ids)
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
            theme = _require_str(p, "theme").strip()
            return ws.model_copy(update={"active_theme": theme}), {"active_theme": theme}
        if cmd == "companion.set_character":
            char = _require_str(p, "character").strip()
            return ws.model_copy(update={"companion_character": char}), {
                "companion_character": char
            }
        if cmd == "ui.layout":
            raw_layout = p.get("layout", {})
            if not isinstance(raw_layout, dict):
                raise ValueError("ui.layout 'layout' must be a JSON object.")
            merged = {**ws.ui_layout, **raw_layout}
            return ws.model_copy(update={"ui_layout": merged}), {"ui_layout": merged}

        # --- compiler.run ---
        if cmd == "compiler.build_partial":
            target = _require_str(p, "target_item_id")
            if "engine" in p or self._compiler is not None:
                self._build_compile_request(envelope)
            includeonly = render_partial_includeonly(target, ws.timeline, ws.files)
            log_line = f"[{cmd}] deterministic dry-run {includeonly}"
            return ws.model_copy(update={"compiler_logs": [*ws.compiler_logs, log_line]}), {
                "status": "ok",
                "includeonly": includeonly,
                "log": log_line,
            }
        if cmd == "compiler.build_full":
            if "engine" in p or self._compiler is not None:
                self._build_compile_request(envelope)
            log_line = f"[{cmd}] deterministic dry-run target=all"
            return ws.model_copy(update={"compiler_logs": [*ws.compiler_logs, log_line]}), {
                "status": "ok",
                "log": log_line,
            }

        # --- workspace.delete ---
        if cmd == "fs.delete":
            file_id = _require_str(p, "file_id")
            if file_id not in ws.files:
                raise ResourceNotFoundError(f"File {file_id!r} not found.")
            new_files = {k: v for k, v in ws.files.items() if k != file_id}
            # Unlink any timeline item referencing the deleted file and re-sync main.tex
            had_link = any(item.linked_file_id == file_id for item in ws.timeline)
            new_timeline = [
                item.model_copy(update={"linked_file_id": None, "include_in_latex": False})
                if item.linked_file_id == file_id
                else item
                for item in ws.timeline
            ]
            next_ws = ws.model_copy(update={"files": new_files, "timeline": new_timeline})
            if had_link:
                next_ws, _ = sync_main_tex(next_ws)
            return next_ws, {"deleted_file_id": file_id}
        if cmd == "timeline.remove":
            item_id = _require_str(p, "item_id")
            remaining = [item for item in ws.timeline if item.id != item_id]
            if len(remaining) == len(ws.timeline):
                raise ResourceNotFoundError(f"Timeline item {item_id!r} not found.")
            reindexed = [
                item.model_copy(update={"position": idx}) for idx, item in enumerate(remaining)
            ]
            next_ws = ws.model_copy(update={"timeline": reindexed})
            synced_ws, includes = sync_main_tex(next_ws)
            return synced_ws, {"removed_item_id": item_id, "latex_includes": includes}
        if cmd == "library.remove":
            lib_id = _require_str(p, "library_item_id")
            remaining_lib = [item for item in ws.library if item.id != lib_id]
            if len(remaining_lib) == len(ws.library):
                raise ResourceNotFoundError(f"Library item {lib_id!r} not found.")
            return ws.model_copy(update={"library": remaining_lib}), {
                "removed_library_item_id": lib_id
            }

        raise ValueError(f"Unhandled command: {cmd!r}")
