import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  DockviewReact,
  type DockviewReadyEvent,
  type IDockviewPanelProps,
} from "dockview";
import "dockview/dist/styles/dockview.css";
import {
  Command,
  History,
  Lock,
  Plus,
  RotateCcw,
  Save,
  ShieldAlert,
  Sparkles,
} from "lucide-react";

import { ApprovalModal, HistoryModal } from "./components/ApprovalAndUndoModal";
import { CodeMirrorEditor } from "./components/CodeMirrorEditor";
import { CommandPalette, type PaletteAction } from "./components/CommandPalette";
import { DafpusDrawer } from "./components/DafpusDrawer";
import { VerticalTimelinePanel } from "./components/VerticalTimelinePanel";
import { PermissionProvider, usePermissions } from "./context/PermissionContext";
import { ThesisApiClient } from "./lib/api";
import { applyJsonPatch } from "./lib/jsonPatch";
import type {
  AgUiEvent,
  AuditEntry,
  Checkpoint,
  CitationStyle,
  CommandResult,
  DafpusBuildResult,
  JsonPatchOp,
  PendingApproval,
  PermissionMode,
  ThemeId,
  WorkspaceState,
} from "./types/domain";

interface IdeDockContextValue {
  workspace: WorkspaceState;
  activeFileId: string | null;
  draftContent: string;
  isDirty: boolean;
  partialTargetId: string | null;
  dafpus: DafpusBuildResult | null;
  citationStyle: CitationStyle;
  onSelectFile: (fileId: string) => void;
  onDraftChange: (next: string) => void;
  onSaveFile: () => Promise<void>;
  onSelectPartialTarget: (itemId: string | null) => void;
  onAddChapter: (title: string, path: string, includeInLatex: boolean) => Promise<void>;
  onReorderTimeline: (orderedIds: string[]) => Promise<void>;
  onRenameTimeline: (itemId: string, newTitle: string) => Promise<void>;
  onRemoveTimeline: (itemId: string) => Promise<void>;
  onChangeStyle: (style: CitationStyle) => void;
  onInsertCite: (citeKey: string) => void;
  onAddManualReference: (params: {
    title: string;
    authors: string[];
    year: number | null;
    venue: string;
    doi: string | null;
  }) => Promise<void>;
  onExportZip: () => Promise<void>;
}

const IdeDockContext = createContext<IdeDockContextValue | null>(null);

function useIdeDock(): IdeDockContextValue {
  const ctx = useContext(IdeDockContext);
  if (!ctx) throw new Error("IdeDockContext missing.");
  return ctx;
}

function TimelineDockPanel(_props: IDockviewPanelProps) {
  const ctx = useIdeDock();
  return (
    <VerticalTimelinePanel
      timeline={ctx.workspace.timeline}
      files={ctx.workspace.files}
      activeFileId={ctx.activeFileId}
      partialTargetId={ctx.partialTargetId}
      onSelectFile={ctx.onSelectFile}
      onSelectPartialTarget={ctx.onSelectPartialTarget}
      onAddChapter={ctx.onAddChapter}
      onReorder={ctx.onReorderTimeline}
      onRename={ctx.onRenameTimeline}
      onRemove={ctx.onRemoveTimeline}
    />
  );
}

function EditorDockPanel(_props: IDockviewPanelProps) {
  const ctx = useIdeDock();
  const { isReadOnly, canMutate } = usePermissions();

  const fileList = useMemo(
    () =>
      Object.values(ctx.workspace.files).sort((a, b) => {
        if (a.path === "main.tex") return -1;
        if (b.path === "main.tex") return 1;
        return a.path.localeCompare(b.path);
      }),
    [ctx.workspace.files],
  );

  const activeFile = ctx.activeFileId ? ctx.workspace.files[ctx.activeFileId] : undefined;
  const isMainTex = activeFile?.path === "main.tex";
  const editorLocked = isReadOnly || isMainTex || !activeFile;

  return (
    <div className="panel-root" data-testid="editor-dock-panel">
      <div className="editor-tabs">
        {fileList.length === 0 ? (
          <span style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
            Belum ada file — buat bab pertama dari Vertical Timeline.
          </span>
        ) : (
          fileList.map((file) => (
            <button
              key={file.id}
              type="button"
              className={`editor-tab ${file.id === ctx.activeFileId ? "active" : ""}`}
              onClick={() => ctx.onSelectFile(file.id)}
            >
              <span>{file.path}</span>
              {file.path === "main.tex" && <span className="badge accent">auto-sync</span>}
            </button>
          ))
        )}
      </div>

      <CodeMirrorEditor
        value={activeFile ? ctx.draftContent : ""}
        readOnly={editorLocked}
        placeholderText={
          isMainTex
            ? "main.tex disinkronkan otomatis dari urutan Vertical Timeline."
            : "Tulis argumen ilmiah di sini... Gunakan \\cite{key} untuk sitasi otomatis."
        }
        onChange={ctx.onDraftChange}
        onSaveShortcut={() => {
          if (!editorLocked) void ctx.onSaveFile();
        }}
      />

      <div className="editor-footer">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span>{activeFile ? activeFile.path : "Tidak ada file aktif"}</span>
          {isMainTex && <span className="badge accent">Read-only (auto-synced)</span>}
          {isReadOnly && (
            <span className="badge danger">
              <Lock size={10} /> Read-Only
            </span>
          )}
          {ctx.partialTargetId && (
            <span className="badge warn">Partial \includeonly: {ctx.partialTargetId}</span>
          )}
        </div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={editorLocked || !ctx.isDirty || !canMutate("files.write")}
          onClick={() => void ctx.onSaveFile()}
        >
          <Save size={13} />
          <span>{ctx.isDirty ? "Simpan (Cmd+S)" : "Tersimpan"}</span>
        </button>
      </div>
    </div>
  );
}

function DafpusDockPanel(_props: IDockviewPanelProps) {
  const ctx = useIdeDock();
  return (
    <DafpusDrawer
      dafpus={ctx.dafpus}
      library={ctx.workspace.library}
      style={ctx.citationStyle}
      onChangeStyle={ctx.onChangeStyle}
      onInsertCite={ctx.onInsertCite}
      onAddManualReference={ctx.onAddManualReference}
      onExportZip={ctx.onExportZip}
    />
  );
}

const DOCK_COMPONENTS = {
  timeline: TimelineDockPanel,
  editor: EditorDockPanel,
  dafpus: DafpusDockPanel,
};

export interface AppProps {
  apiClient?: ThesisApiClient;
  initialUserId?: string;
}

export function App({ apiClient, initialUserId = "researcher_1" }: AppProps) {
  const api = useMemo(
    () => apiClient ?? new ThesisApiClient({ userId: initialUserId }),
    [apiClient, initialUserId],
  );

  const [theme, setTheme] = useState<ThemeId>("dark-warm");
  const [workspaces, setWorkspaces] = useState<WorkspaceState[]>([]);
  const [workspace, setWorkspace] = useState<WorkspaceState | null>(null);
  const [activeFileId, setActiveFileId] = useState<string | null>(null);
  const [draftContent, setDraftContent] = useState("");
  const [partialTargetId, setPartialTargetId] = useState<string | null>(null);
  const [citationStyle, setCitationStyle] = useState<CitationStyle>("apa7");
  const [dafpus, setDafpus] = useState<DafpusBuildResult | null>(null);
  const [approvals, setApprovals] = useState<PendingApproval[]>([]);
  const [checkpoints, setCheckpoints] = useState<Checkpoint[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditEntry[]>([]);
  const [sseStatus, setSseStatus] = useState<"connected" | "disconnected">("disconnected");

  const [showApprovals, setShowApprovals] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [showPalette, setShowPalette] = useState(false);
  const [toast, setToast] = useState<{ text: string; isError?: boolean } | null>(null);
  const toastTimer = useRef<number | null>(null);
  const citationStyleRef = useRef<CitationStyle>(citationStyle);
  citationStyleRef.current = citationStyle;
  const lastSyncedFileRef = useRef<{ fileId: string | null; content: string }>({
    fileId: null,
    content: "",
  });

  const notify = useCallback((text: string, isError = false) => {
    setToast({ text, isError });
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 4200);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const onKeyDown = (ev: KeyboardEvent) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "k") {
        ev.preventDefault();
        setShowPalette((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const refreshSidecars = useCallback(
    async (wsId: string, style: CitationStyle) => {
      const [daf, aprs, cps, aud] = await Promise.all([
        api.getDafpus(wsId, style),
        api.listApprovals(wsId),
        api.listCheckpoints(wsId),
        api.listAudit(wsId),
      ]);
      setDafpus(daf);
      setApprovals(aprs);
      setCheckpoints(cps);
      setAuditLogs(aud);
    },
    [api],
  );

  // Bootstrap initial workspace
  useEffect(() => {
    let active = true;
    const bootstrap = async () => {
      try {
        let list = await api.listWorkspaces();
        if (list.length === 0) {
          const created = await api.createWorkspace({
            title: "Skripsi Utama",
            permission_mode: "auto_pilot",
            citation_style: "apa7",
          });
          list = [created];
        }
        if (!active) return;
        setWorkspaces(list);
        const first = list[0];
        setWorkspace(first);
        setCitationStyle(first.citation_style);
        await refreshSidecars(first.id, first.citation_style);
      } catch (err) {
        if (!active) return;
        notify(err instanceof Error ? err.message : "Gagal terhubung ke backend orchestrator.", true);
      }
    };
    void bootstrap();
    return () => {
      active = false;
    };
  }, [api, notify, refreshSidecars]);

  // Keep activeFileId & draftContent synced without clobbering unsaved drafts on unrelated SSE deltas
  useEffect(() => {
    if (!workspace) return;
    if (activeFileId && workspace.files[activeFileId]) {
      const serverContent = workspace.files[activeFileId].content;
      const prev = lastSyncedFileRef.current;
      if (prev.fileId !== activeFileId || prev.content !== serverContent) {
        lastSyncedFileRef.current = { fileId: activeFileId, content: serverContent };
        setDraftContent(serverContent);
      }
      return;
    }
    const preferred =
      Object.values(workspace.files).find((f) => f.path !== "main.tex") ??
      Object.values(workspace.files)[0];
    const nextId = preferred ? preferred.id : null;
    const nextContent = preferred ? preferred.content : "";
    lastSyncedFileRef.current = { fileId: nextId, content: nextContent };
    setActiveFileId(nextId);
    setDraftContent(nextContent);
  }, [workspace, activeFileId]);

  // Live AG-UI SSE subscription (stable per workspace.id; never reconnects on citationStyle toggle)
  useEffect(() => {
    if (!workspace) return;
    const wsId = workspace.id;
    return api.subscribeEvents(
      wsId,
      (event: AgUiEvent) => {
        if (event.event_type === "STATE_SNAPSHOT" && event.payload.workspace) {
          setWorkspace(event.payload.workspace as WorkspaceState);
        } else if (event.event_type === "STATE_DELTA" && Array.isArray(event.payload.patch)) {
          setWorkspace((prev) =>
            prev ? applyJsonPatch(prev, event.payload.patch as JsonPatchOp[]) : prev,
          );
          void refreshSidecars(wsId, citationStyleRef.current);
        } else if (
          event.event_type === "APPROVAL_REQUIRED" ||
          event.event_type === "APPROVAL_RESOLVED"
        ) {
          void refreshSidecars(wsId, citationStyleRef.current);
        }
      },
      setSseStatus,
    );
  }, [api, workspace?.id, refreshSidecars]);

  // Recompute Dafpus whenever citation style changes
  useEffect(() => {
    if (!workspace) return;
    void api.getDafpus(workspace.id, citationStyle).then(setDafpus).catch(() => {});
  }, [api, workspace?.id, citationStyle]);

  const handleCommandOutcome = useCallback(
    async (res: CommandResult, successMessage: string) => {
      if (!workspace) return;
      if (res.decision === "denied") {
        notify(`Ditolak Policy Gate: ${res.reason}`, true);
        return;
      }
      if (res.decision === "pending_approval") {
        notify(`Menunggu persetujuan (${res.approval_id ?? "pending"}) — buka panel Approvals.`);
        await refreshSidecars(workspace.id, citationStyle);
        setShowApprovals(true);
        return;
      }
      const updated = await api.getWorkspace(workspace.id);
      setWorkspace(updated);
      setWorkspaces((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
      await refreshSidecars(updated.id, citationStyle);
      notify(successMessage);
    },
    [api, citationStyle, notify, refreshSidecars, workspace],
  );

  const handleChangeMode = useCallback(
    async (nextMode: PermissionMode) => {
      if (!workspace) return;
      try {
        const updated = await api.updatePermissionMode(workspace.id, nextMode);
        setWorkspace(updated);
        setWorkspaces((prev) => prev.map((w) => (w.id === updated.id ? updated : w)));
        notify(`Permission mode diubah ke ${nextMode}.`);
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal mengubah mode.", true);
      }
    },
    [api, notify, workspace],
  );

  const handleCreateWorkspace = useCallback(async () => {
    const title = window.prompt("Judul workspace tesis baru:", "Skripsi Baru");
    if (!title || !title.trim()) return;
    try {
      const created = await api.createWorkspace({
        title: title.trim(),
        permission_mode: "approve_edits",
        citation_style: "apa7",
      });
      setWorkspaces((prev) => [...prev, created]);
      setWorkspace(created);
      setActiveFileId(null);
      setPartialTargetId(null);
      await refreshSidecars(created.id, created.citation_style);
      notify(`Workspace "${created.title}" dibuat.`);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Gagal membuat workspace.", true);
    }
  }, [api, notify, refreshSidecars]);

  const handleSaveFile = useCallback(async () => {
    if (!workspace || !activeFileId) return;
    try {
      const res = await api.executeCommand(workspace.id, {
        command: "files.edit",
        group: "files.write",
        declaredMode: workspace.permission_mode,
        payload: { file_id: activeFileId, content: draftContent },
        rationale: `Save edits to ${workspace.files[activeFileId]?.path ?? activeFileId}`,
      });
      await handleCommandOutcome(res, "Naskah tersimpan & Auto-Dafpus diperbarui.");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Gagal menyimpan file.", true);
    }
  }, [api, activeFileId, draftContent, handleCommandOutcome, notify, workspace]);

  const handleAddChapter = useCallback(
    async (title: string, path: string, includeInLatex: boolean) => {
      if (!workspace) return;
      try {
        const createRes = await api.executeCommand(workspace.id, {
          command: "fs.create",
          group: "files.write",
          declaredMode: workspace.permission_mode,
          payload: {
            path,
            content: `\\chapter{${title}}\n\nMulai menulis ${title} di sini.\n`,
          },
          rationale: `Create chapter file ${path}`,
        });
        if (createRes.decision !== "executed") {
          await handleCommandOutcome(createRes, "File bab dibuat.");
          return;
        }
        const createdFileId = String(createRes.data.file_id);
        const tlRes = await api.executeCommand(workspace.id, {
          command: "timeline.add",
          group: "timeline.write",
          declaredMode: workspace.permission_mode,
          payload: {
            title,
            linked_file_id: createdFileId,
            kind: includeInLatex ? "manuscript" : "notes",
            include_in_latex: includeInLatex,
          },
          rationale: `Add chapter "${title}" to Vertical Timeline`,
        });
        await handleCommandOutcome(tlRes, `Bab "${title}" ditambahkan & main.tex disinkronkan.`);
        setActiveFileId(createdFileId);
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal menambah bab.", true);
      }
    },
    [api, handleCommandOutcome, notify, workspace],
  );

  const handleReorderTimeline = useCallback(
    async (orderedIds: string[]) => {
      if (!workspace) return;
      try {
        const res = await api.executeCommand(workspace.id, {
          command: "timeline.reorder",
          group: "timeline.write",
          declaredMode: workspace.permission_mode,
          payload: { ordered_ids: orderedIds },
          rationale: "Reorder chapters in Vertical Timeline",
        });
        await handleCommandOutcome(res, "Urutan timeline & \\include{} di main.tex disinkronkan.");
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal mengubah urutan timeline.", true);
      }
    },
    [api, handleCommandOutcome, notify, workspace],
  );

  const handleRenameTimeline = useCallback(
    async (itemId: string, newTitle: string) => {
      if (!workspace) return;
      try {
        const res = await api.executeCommand(workspace.id, {
          command: "timeline.rename",
          group: "timeline.write",
          declaredMode: workspace.permission_mode,
          payload: { item_id: itemId, title: newTitle },
          rationale: `Rename timeline item ${itemId}`,
        });
        await handleCommandOutcome(res, "Judul bab diperbarui.");
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal mengubah judul bab.", true);
      }
    },
    [api, handleCommandOutcome, notify, workspace],
  );

  const handleRemoveTimeline = useCallback(
    async (itemId: string) => {
      if (!workspace) return;
      try {
        const res = await api.executeCommand(workspace.id, {
          command: "timeline.remove",
          group: "workspace.delete",
          declaredMode: workspace.permission_mode,
          payload: { item_id: itemId },
          rationale: `Remove timeline item ${itemId}`,
        });
        await handleCommandOutcome(res, "Bab dihapus dari timeline.");
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal menghapus bab.", true);
      }
    },
    [api, handleCommandOutcome, notify, workspace],
  );

  const handleAddManualReference = useCallback(
    async (params: {
      title: string;
      authors: string[];
      year: number | null;
      venue: string;
      doi: string | null;
    }) => {
      if (!workspace) return;
      try {
        const res = await api.executeCommand(workspace.id, {
          command: "library.add",
          group: "files.write",
          declaredMode: workspace.permission_mode,
          payload: {
            items: [
              {
                id: `man_${Date.now().toString(36)}`,
                source: "manual",
                doi: params.doi,
                cite_key: "",
                title: params.title,
                authors: params.authors,
                year: params.year,
                venue: params.venue,
                entry_type: "article",
              },
            ],
          },
          rationale: `Add manual reference "${params.title}"`,
        });
        await handleCommandOutcome(res, "Referensi ditambahkan ke Library.");
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal menambah referensi.", true);
      }
    },
    [api, handleCommandOutcome, notify, workspace],
  );

  const handleInsertCite = useCallback(
    (citeKey: string) => {
      if (!workspace || !activeFileId) {
        notify("Pilih file bab terlebih dahulu sebelum menyisipkan sitasi.", true);
        return;
      }
      if (workspace.files[activeFileId]?.path === "main.tex") {
        notify("Sisipkan sitasi di file bab (.tex), bukan di main.tex.", true);
        return;
      }
      setDraftContent((prev) => `${prev}${prev.endsWith(" ") || !prev ? "" : " "}\\cite{${citeKey}}`);
      notify(`\\cite{${citeKey}} disisipkan — tekan Simpan (Cmd+S) untuk memperbarui Auto-Dafpus.`);
    },
    [activeFileId, notify, workspace],
  );

  const handleResolveApproval = useCallback(
    async (approvalId: string, approve: boolean) => {
      if (!workspace) return;
      try {
        const res = await api.resolveApproval(workspace.id, approvalId, approve);
        const updated = await api.getWorkspace(workspace.id);
        setWorkspace(updated);
        await refreshSidecars(updated.id, citationStyle);
        notify(
          approve
            ? `Approval ${approvalId} disetujui (${res.decision}).`
            : `Approval ${approvalId} ditolak.`,
        );
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal memproses approval.", true);
      }
    },
    [api, citationStyle, notify, refreshSidecars, workspace],
  );

  const handleUndoCheckpoint = useCallback(
    async (checkpointId: string) => {
      if (!workspace) return;
      try {
        const restored = await api.undoCheckpoint(workspace.id, checkpointId);
        setWorkspace(restored);
        await refreshSidecars(restored.id, citationStyle);
        notify(`Workspace dipulihkan ke checkpoint ${checkpointId}.`);
      } catch (err) {
        notify(err instanceof Error ? err.message : "Gagal melakukan Undo.", true);
      }
    },
    [api, citationStyle, notify, refreshSidecars, workspace],
  );

  const handleExportZip = useCallback(async () => {
    if (!workspace) return;
    try {
      const blob = await api.downloadExportZip(workspace.id, citationStyle);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${workspace.id}.zip`;
      link.click();
      URL.revokeObjectURL(url);
      notify("Paket naskah .zip (Strict Cited-Only) berhasil diunduh.");
    } catch (err) {
      notify(err instanceof Error ? err.message : "Gagal mengunduh .zip.", true);
    }
  }, [api, citationStyle, notify, workspace]);

  const onDockReady = useCallback((event: DockviewReadyEvent) => {
    const timelinePanel = event.api.addPanel({
      id: "panel-timeline",
      component: "timeline",
      title: "Vertical Timeline",
    });
    const editorPanel = event.api.addPanel({
      id: "panel-editor",
      component: "editor",
      title: "Manuscript Editor",
      position: { referencePanel: timelinePanel, direction: "right" },
    });
    event.api.addPanel({
      id: "panel-dafpus",
      component: "dafpus",
      title: "Auto-Dafpus",
      position: { referencePanel: editorPanel, direction: "right" },
    });
    timelinePanel.api.setSize({ width: 290 });
  }, []);

  const pendingCount = approvals.filter((a) => a.status === "pending").length;
  const latestCheckpoint = checkpoints[checkpoints.length - 1];
  const isDirty = Boolean(
    workspace && activeFileId && workspace.files[activeFileId]?.content !== draftContent,
  );

  const paletteActions = useMemo<PaletteAction[]>(
    () => [
      { id: "theme-dark", label: "Tema: Dark Warm", run: () => setTheme("dark-warm") },
      { id: "theme-light", label: "Tema: Paper Light", run: () => setTheme("paper-light") },
      { id: "theme-sepia", label: "Tema: Sepia Focus", run: () => setTheme("sepia-focus") },
      {
        id: "mode-ro",
        label: "Permission Mode: Read-Only",
        run: () => void handleChangeMode("read_only"),
      },
      {
        id: "mode-ae",
        label: "Permission Mode: Approve Edits",
        run: () => void handleChangeMode("approve_edits"),
      },
      {
        id: "mode-ap",
        label: "Permission Mode: Auto-Pilot",
        run: () => void handleChangeMode("auto_pilot"),
      },
      {
        id: "export-zip",
        label: "Export Manuscript (.zip Strict Cited-Only)",
        run: () => void handleExportZip(),
      },
      {
        id: "undo-latest",
        label: "1-Click Undo (Restore Latest Checkpoint)",
        run: () => {
          if (latestCheckpoint) void handleUndoCheckpoint(latestCheckpoint.id);
        },
      },
    ],
    [handleChangeMode, handleExportZip, handleUndoCheckpoint, latestCheckpoint],
  );

  if (!workspace) {
    return (
      <div className="ide-shell" style={{ display: "grid", placeItems: "center" }}>
        <div style={{ textAlign: "center", color: "var(--text-muted)" }}>
          <Sparkles size={24} color="var(--accent)" />
          <p>Menghubungkan ke Thesis Companion Deterministic Orchestrator...</p>
          {toast && <p style={{ color: "var(--danger)" }}>{toast.text}</p>}
        </div>
      </div>
    );
  }

  const dockValue: IdeDockContextValue = {
    workspace,
    activeFileId,
    draftContent,
    isDirty,
    partialTargetId,
    dafpus,
    citationStyle,
    onSelectFile: setActiveFileId,
    onDraftChange: setDraftContent,
    onSaveFile: handleSaveFile,
    onSelectPartialTarget: setPartialTargetId,
    onAddChapter: handleAddChapter,
    onReorderTimeline: handleReorderTimeline,
    onRenameTimeline: handleRenameTimeline,
    onRemoveTimeline: handleRemoveTimeline,
    onChangeStyle: setCitationStyle,
    onInsertCite: handleInsertCite,
    onAddManualReference: handleAddManualReference,
    onExportZip: handleExportZip,
  };

  return (
    <PermissionProvider mode={workspace.permission_mode} onChangeMode={handleChangeMode}>
      <IdeDockContext.Provider value={dockValue}>
        <div className="ide-shell">
          <header className="topbar">
            <div className="topbar-left">
              <div className="brand-mark">
                <span className="brand-badge">TC</span>
                <span>Thesis Companion</span>
              </div>

              <select
                aria-label="Pilih Workspace"
                className="select-input"
                value={workspace.id}
                onChange={(e) => {
                  const found = workspaces.find((w) => w.id === e.target.value);
                  if (found) {
                    setWorkspace(found);
                    setActiveFileId(null);
                    void refreshSidecars(found.id, found.citation_style);
                  }
                }}
              >
                {workspaces.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.title}
                  </option>
                ))}
              </select>

              <button type="button" className="btn btn-icon" onClick={() => void handleCreateWorkspace()} title="Workspace baru">
                <Plus size={14} />
              </button>

              <div className="mode-pills" role="group" aria-label="Permission Mode">
                {(["read_only", "approve_edits", "auto_pilot"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    className={`mode-pill ${workspace.permission_mode === m ? `active ${m}` : ""}`}
                    onClick={() => void handleChangeMode(m)}
                  >
                    {m === "read_only"
                      ? "Read-Only"
                      : m === "approve_edits"
                        ? "Approve Edits"
                        : "Auto-Pilot"}
                  </button>
                ))}
              </div>
            </div>

            <div className="topbar-right">
              <span className="status-dot" title="Status AG-UI SSE Live Sync">
                <span className={`dot ${sseStatus === "connected" ? "live" : ""}`} />
                <span>{sseStatus === "connected" ? "SSE Live" : "Offline"}</span>
              </span>

              <button
                type="button"
                className={`btn ${pendingCount > 0 ? "btn-primary" : ""}`}
                onClick={() => setShowApprovals(true)}
              >
                <ShieldAlert size={14} />
                <span>Approvals ({pendingCount})</span>
              </button>

              <button
                type="button"
                className="btn"
                disabled={!latestCheckpoint || workspace.permission_mode === "read_only"}
                onClick={() => {
                  if (latestCheckpoint) void handleUndoCheckpoint(latestCheckpoint.id);
                }}
                title="1-Click Undo ke checkpoint terakhir"
              >
                <RotateCcw size={14} />
                <span>Undo</span>
              </button>

              <button type="button" className="btn" onClick={() => setShowHistory(true)}>
                <History size={14} />
                <span>History</span>
              </button>

              <select
                aria-label="Tema IDE"
                className="select-input"
                value={theme}
                onChange={(e) => setTheme(e.target.value as ThemeId)}
              >
                <option value="dark-warm">Dark Warm</option>
                <option value="paper-light">Paper Light</option>
                <option value="sepia-focus">Sepia Focus</option>
              </select>

              <button type="button" className="btn" onClick={() => setShowPalette(true)}>
                <Command size={13} />
                <span>Cmd+K</span>
              </button>
            </div>
          </header>

          <main className="workspace-area">
            <DockviewReact
              className={`dock-host ${
                theme === "dark-warm" ? "dockview-theme-abyss" : "dockview-theme-light"
              }`}
              components={DOCK_COMPONENTS}
              onReady={onDockReady}
            />
          </main>

          <ApprovalModal
            open={showApprovals}
            approvals={approvals}
            onResolve={handleResolveApproval}
            onClose={() => setShowApprovals(false)}
          />
          <HistoryModal
            open={showHistory}
            checkpoints={checkpoints}
            auditLogs={auditLogs}
            isReadOnly={workspace.permission_mode === "read_only"}
            onUndo={handleUndoCheckpoint}
            onClose={() => setShowHistory(false)}
          />
          <CommandPalette
            open={showPalette}
            actions={paletteActions}
            onClose={() => setShowPalette(false)}
          />

          {toast && (
            <div className={`toast ${toast.isError ? "error" : ""}`} role="status">
              {toast.text}
            </div>
          )}
        </div>
      </IdeDockContext.Provider>
    </PermissionProvider>
  );
}

export default App;
