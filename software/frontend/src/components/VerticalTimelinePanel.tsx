import { useState, type FormEvent } from "react";
import { ArrowDown, ArrowUp, FilePlus2, FileText, Pencil, Trash2 } from "lucide-react";
import { usePermissions } from "../context/PermissionContext";
import type { TimelineItem, WorkspaceFile } from "../types/domain";

export interface VerticalTimelinePanelProps {
  timeline: TimelineItem[];
  files: Record<string, WorkspaceFile>;
  activeFileId: string | null;
  partialTargetId: string | null;
  onSelectFile: (fileId: string) => void;
  onSelectPartialTarget: (itemId: string | null) => void;
  onAddChapter: (title: string, path: string, includeInLatex: boolean) => Promise<void>;
  onReorder: (orderedIds: string[]) => Promise<void>;
  onRename: (itemId: string, newTitle: string) => Promise<void>;
  onRemove: (itemId: string) => Promise<void>;
}

export function VerticalTimelinePanel({
  timeline,
  files,
  activeFileId,
  partialTargetId,
  onSelectFile,
  onSelectPartialTarget,
  onAddChapter,
  onReorder,
  onRename,
  onRemove,
}: VerticalTimelinePanelProps) {
  const { canMutate, isReadOnly } = usePermissions();
  const canEditTimeline = canMutate("timeline.write");
  const canDelete = canMutate("workspace.delete");

  const [showAdd, setShowAdd] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newPath, setNewPath] = useState("");
  const [includeInLatex, setIncludeInLatex] = useState(true);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");

  const ordered = [...timeline].sort((a, b) => a.position - b.position);

  const handleCreate = async (ev: FormEvent) => {
    ev.preventDefault();
    const title = newTitle.trim();
    if (!title) return;
    const slug = title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_|_$/g, "");
    const defaultPath = `chapters/${String(ordered.length + 1).padStart(2, "0")}_${slug || "section"}.tex`;
    const targetPath = newPath.trim() || defaultPath;
    await onAddChapter(title, targetPath, includeInLatex);
    setNewTitle("");
    setNewPath("");
    setIncludeInLatex(true);
    setShowAdd(false);
  };

  const moveItem = async (index: number, delta: -1 | 1) => {
    const targetIdx = index + delta;
    if (targetIdx < 0 || targetIdx >= ordered.length) return;
    const ids = ordered.map((item) => item.id);
    const [moved] = ids.splice(index, 1);
    ids.splice(targetIdx, 0, moved);
    await onReorder(ids);
  };

  const submitRename = async (itemId: string) => {
    const cleaned = renameDraft.trim();
    if (cleaned) {
      await onRename(itemId, cleaned);
    }
    setRenamingId(null);
    setRenameDraft("");
  };

  return (
    <div className="panel-root" data-testid="vertical-timeline-panel">
      <div className="panel-header">
        <h2 className="panel-title">Vertical Timeline</h2>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!canEditTimeline}
          title={isReadOnly ? "Workspace terkunci di Read-Only" : "Tambah bab baru"}
          onClick={() => setShowAdd((prev) => !prev)}
        >
          <FilePlus2 size={14} />
          <span>Bab Baru</span>
        </button>
      </div>

      <div className="panel-body">
        {showAdd && (
          <form className="add-form" onSubmit={(e) => void handleCreate(e)}>
            <input
              className="text-input"
              placeholder="Judul bab (mis. Bab 1 Pendahuluan)"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              required
            />
            <input
              className="text-input"
              placeholder="Path opsional (mis. chapters/01_intro.tex)"
              value={newPath}
              onChange={(e) => setNewPath(e.target.value)}
            />
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.78rem" }}>
              <input
                type="checkbox"
                checked={includeInLatex}
                onChange={(e) => setIncludeInLatex(e.target.checked)}
              />
              <span>Sertakan dalam <code>\include&#123;&#125;</code> di <code>main.tex</code></span>
            </label>
            <div style={{ display: "flex", gap: 6 }}>
              <button type="submit" className="btn btn-primary">
                Simpan Bab
              </button>
              <button type="button" className="btn" onClick={() => setShowAdd(false)}>
                Batal
              </button>
            </div>
          </form>
        )}

        {ordered.length === 0 ? (
          <div className="ref-item" style={{ color: "var(--text-muted)" }}>
            Belum ada bab di Vertical Timeline. Klik <strong>Bab Baru</strong> untuk memulai naskah
            dan menyinkronkan <code>main.tex</code> secara otomatis.
          </div>
        ) : (
          <div className="timeline-list">
            {ordered.map((item, idx) => {
              const linked = item.linked_file_id ? files[item.linked_file_id] : undefined;
              const isSelected = Boolean(item.linked_file_id && item.linked_file_id === activeFileId);
              const isPartial = partialTargetId === item.id;

              return (
                <div
                  key={item.id}
                  className={`timeline-card ${isSelected ? "active" : ""}`}
                  onClick={() => {
                    if (item.linked_file_id) onSelectFile(item.linked_file_id);
                  }}
                >
                  <div className="timeline-row">
                    {renamingId === item.id ? (
                      <div
                        style={{ display: "flex", gap: 4, flex: 1 }}
                        onClick={(e) => e.stopPropagation()}
                      >
                        <input
                          className="text-input"
                          style={{ flex: 1 }}
                          value={renameDraft}
                          onChange={(e) => setRenameDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") void submitRename(item.id);
                            if (e.key === "Escape") setRenamingId(null);
                          }}
                          autoFocus
                        />
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => void submitRename(item.id)}
                        >
                          OK
                        </button>
                      </div>
                    ) : (
                      <div className="timeline-title">
                        {idx + 1}. {item.title}
                      </div>
                    )}

                    <div
                      style={{ display: "flex", gap: 3, flexShrink: 0 }}
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        className="btn btn-icon"
                        aria-label={`Pindah ${item.title} ke atas`}
                        disabled={!canEditTimeline || idx === 0}
                        onClick={() => void moveItem(idx, -1)}
                      >
                        <ArrowUp size={13} />
                      </button>
                      <button
                        type="button"
                        className="btn btn-icon"
                        aria-label={`Pindah ${item.title} ke bawah`}
                        disabled={!canEditTimeline || idx === ordered.length - 1}
                        onClick={() => void moveItem(idx, 1)}
                      >
                        <ArrowDown size={13} />
                      </button>
                      <button
                        type="button"
                        className="btn btn-icon"
                        aria-label={`Ubah judul ${item.title}`}
                        disabled={!canEditTimeline}
                        onClick={() => {
                          setRenamingId(item.id);
                          setRenameDraft(item.title);
                        }}
                      >
                        <Pencil size={13} />
                      </button>
                      <button
                        type="button"
                        className="btn btn-icon"
                        aria-label={`Hapus ${item.title}`}
                        disabled={!canDelete}
                        onClick={() => void onRemove(item.id)}
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </div>

                  <div className="timeline-meta">
                    <FileText size={12} />
                    <span>{linked ? linked.path : "tanpa file"}</span>
                    <span className={`badge ${item.include_in_latex ? "ok" : ""}`}>
                      {item.include_in_latex ? "\\include" : "draft"}
                    </span>
                    {item.include_in_latex && (
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: "1px 6px", fontSize: "0.7rem" }}
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectPartialTarget(isPartial ? null : item.id);
                        }}
                      >
                        {isPartial ? "\\includeonly aktif" : "Fokus bab ini"}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
