export type PermissionMode = "read_only" | "approve_edits" | "auto_pilot";

export type CapabilityGroup =
  | "workspace.read"
  | "library.read"
  | "files.write"
  | "timeline.write"
  | "ui.theme_settings"
  | "compiler.run"
  | "workspace.delete";

export type CitationStyle = "apa7" | "ieee" | "chicago" | "harvard" | "custom_csl";

export type CommandDecision = "executed" | "pending_approval" | "denied";

export type CompanionState =
  | "idle"
  | "thinking"
  | "executing"
  | "waiting_approval"
  | "done";

export type TimelineKind = "manuscript" | "pdf" | "notes" | "appendix";

export type LibrarySource = "upload" | "openalex" | "zotero" | "manual";

export type ThemeId = "dark-warm" | "paper-light" | "sepia-focus";

export interface WorkspaceFile {
  id: string;
  path: string;
  format_ext: string;
  content: string;
}

export interface TimelineItem {
  id: string;
  title: string;
  position: number;
  linked_file_id: string | null;
  kind: TimelineKind;
  include_in_latex: boolean;
}

export interface LibraryItem {
  id: string;
  source: LibrarySource;
  doi: string | null;
  cite_key: string;
  title: string;
  authors: string[];
  year: number | null;
  venue: string;
  url: string | null;
  entry_type: string;
}

export interface WorkspaceState {
  id: string;
  owner_id: string;
  title: string;
  permission_mode: PermissionMode;
  citation_style: CitationStyle;
  active_theme: string;
  companion_character: string;
  ui_layout: Record<string, unknown>;
  files: Record<string, WorkspaceFile>;
  timeline: TimelineItem[];
  library: LibraryItem[];
  compiler_logs: string[];
}

export interface CommandEnvelope {
  command_id: string;
  workspace_id: string;
  actor: "human" | "agent";
  session_id: string;
  declared_mode: PermissionMode;
  declared_groups: CapabilityGroup[];
  command: string;
  payload: Record<string, unknown>;
  rationale: string;
}

export interface JsonPatchOp {
  op: "add" | "remove" | "replace";
  path: string;
  value?: unknown;
}

export interface CommandResult {
  command_id: string;
  workspace_id: string;
  decision: CommandDecision;
  reason: string;
  capability_group: CapabilityGroup | null;
  approval_id: string | null;
  checkpoint_id: string | null;
  data: Record<string, unknown>;
  state_delta: JsonPatchOp[];
}

export interface PendingApproval {
  approval_id: string;
  workspace_id: string;
  requested_by_user_id: string;
  envelope: CommandEnvelope;
  capability_group: CapabilityGroup;
  effective_mode: PermissionMode;
  diff_preview: Record<string, unknown>;
  status: "pending" | "approved" | "rejected";
  created_at: string;
}

export interface Checkpoint {
  id: string;
  workspace_id: string;
  command_id: string;
  capability_group: CapabilityGroup | null;
  created_at: string;
  snapshot: WorkspaceState;
}

export interface AuditEntry {
  id: string;
  workspace_id: string;
  user_id: string;
  actor: "human" | "agent";
  command_id: string;
  command: string;
  capability_group: CapabilityGroup | null;
  effective_mode: PermissionMode;
  decision: CommandDecision;
  reason: string;
  checkpoint_id: string | null;
  approval_id: string | null;
  created_at: string;
}

export interface DafpusBuildResult {
  style: CitationStyle;
  cited_items: LibraryItem[];
  uncited_keys: string[];
  missing_keys: string[];
  bibtex: string;
  formatted_entries: string[];
}

export interface AgUiEvent {
  event_id: string;
  workspace_id: string;
  event_type:
    | "STATE_SNAPSHOT"
    | "STATE_DELTA"
    | "COMPANION_STATE"
    | "APPROVAL_REQUIRED"
    | "APPROVAL_RESOLVED";
  payload: Record<string, unknown>;
  created_at: string;
}
