import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApprovalModal } from "../components/ApprovalAndUndoModal";
import { DafpusDrawer } from "../components/DafpusDrawer";
import { VerticalTimelinePanel } from "../components/VerticalTimelinePanel";
import { PermissionProvider } from "../context/PermissionContext";
import type { DafpusBuildResult, LibraryItem, PendingApproval, TimelineItem, WorkspaceFile } from "../types/domain";

const SAMPLE_FILES: Record<string, WorkspaceFile> = {
  f1: { id: "f1", path: "chapters/01_intro.tex", format_ext: ".tex", content: "Bab 1" },
  f2: { id: "f2", path: "chapters/02_method.tex", format_ext: ".tex", content: "Bab 2" },
};

const SAMPLE_TIMELINE: TimelineItem[] = [
  { id: "t1", title: "Bab 1 Pendahuluan", position: 0, linked_file_id: "f1", kind: "manuscript", include_in_latex: true },
  { id: "t2", title: "Bab 2 Metodologi", position: 1, linked_file_id: "f2", kind: "manuscript", include_in_latex: true },
];

describe("Core Writing Loop UI components", () => {
  it("reorders Vertical Timeline items and locks mutations in read_only mode", async () => {
    const onReorder = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <PermissionProvider mode="auto_pilot" onChangeMode={() => {}}>
        <VerticalTimelinePanel
          timeline={SAMPLE_TIMELINE}
          files={SAMPLE_FILES}
          activeFileId="f1"
          partialTargetId={null}
          onSelectFile={() => {}}
          onSelectPartialTarget={() => {}}
          onAddChapter={async () => {}}
          onReorder={onReorder}
          onRename={async () => {}}
          onRemove={async () => {}}
        />
      </PermissionProvider>,
    );

    const moveDownBtn = screen.getByLabelText("Pindah Bab 1 Pendahuluan ke bawah");
    fireEvent.click(moveDownBtn);
    expect(onReorder).toHaveBeenCalledWith(["t2", "t1"]);

    rerender(
      <PermissionProvider mode="read_only" onChangeMode={() => {}}>
        <VerticalTimelinePanel
          timeline={SAMPLE_TIMELINE}
          files={SAMPLE_FILES}
          activeFileId="f1"
          partialTargetId={null}
          onSelectFile={() => {}}
          onSelectPartialTarget={() => {}}
          onAddChapter={async () => {}}
          onReorder={onReorder}
          onRename={async () => {}}
          onRemove={async () => {}}
        />
      </PermissionProvider>,
    );

    expect(screen.getByText("Bab Baru").closest("button")).toBeDisabled();
    expect(screen.getByLabelText("Pindah Bab 1 Pendahuluan ke bawah")).toBeDisabled();
  });

  it("renders Strict Cited-Only Auto-Dafpus, isolates uncited items, and inserts \\cite{}", () => {
    const library: LibraryItem[] = [
      {
        id: "l1",
        source: "upload",
        doi: null,
        cite_key: "santoso2025",
        title: "Studi Utama",
        authors: ["Budi Santoso"],
        year: 2025,
        venue: "Jurnal AI",
        url: null,
        entry_type: "article",
      },
      {
        id: "l2",
        source: "upload",
        doi: null,
        cite_key: "uncited2025",
        title: "Belum Dikutip",
        authors: ["Andi"],
        year: 2025,
        venue: "Prosiding",
        url: null,
        entry_type: "article",
      },
    ];
    const dafpus: DafpusBuildResult = {
      style: "apa7",
      cited_items: [library[0]],
      uncited_keys: ["uncited2025"],
      missing_keys: ["ghost2024"],
      bibtex: "@article{santoso2025,\n  title = {Studi Utama}\n}",
      formatted_entries: ["Santoso, B. (2025). Studi Utama. Jurnal AI."],
    };

    const onInsertCite = vi.fn();
    const onExportZip = vi.fn().mockResolvedValue(undefined);

    render(
      <PermissionProvider mode="auto_pilot" onChangeMode={() => {}}>
        <DafpusDrawer
          dafpus={dafpus}
          library={library}
          style="apa7"
          onChangeStyle={() => {}}
          onInsertCite={onInsertCite}
          onAddManualReference={async () => {}}
          onExportZip={onExportZip}
        />
      </PermissionProvider>,
    );

    expect(screen.getByText("Cited: 1")).toBeInTheDocument();
    expect(screen.getByText("Uncited (dikecualikan): 1")).toBeInTheDocument();
    expect(screen.getByText("Missing: 1")).toBeInTheDocument();
    expect(screen.getByText(/Santoso, B\. \(2025\)/)).toBeInTheDocument();
    expect(screen.queryByText(/Belum Dikutip/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByText("Library (2)"));
    const citeButtons = screen.getAllByRole("button", { name: /Cite/i });
    fireEvent.click(citeButtons[0]);
    expect(onInsertCite).toHaveBeenCalledWith("santoso2025");
  });

  it("resolves pending approvals cleanly from ApprovalModal", () => {
    const onResolve = vi.fn().mockResolvedValue(undefined);
    const approvals: PendingApproval[] = [
      {
        approval_id: "apr_123",
        workspace_id: "ws_1",
        requested_by_user_id: "researcher_1",
        envelope: {
          command_id: "cmd_1",
          workspace_id: "ws_1",
          actor: "human",
          session_id: "ui",
          declared_mode: "approve_edits",
          declared_groups: ["files.write"],
          command: "files.edit",
          payload: { file_id: "f1" },
          rationale: "Update Bab 1",
        },
        capability_group: "files.write",
        effective_mode: "approve_edits",
        diff_preview: { command: "files.edit" },
        status: "pending",
        created_at: "2026-12-01T00:00:00Z",
      },
    ];

    render(
      <ApprovalModal
        open={true}
        approvals={approvals}
        onResolve={onResolve}
        onClose={() => {}}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /Approve & Execute/i }));
    expect(onResolve).toHaveBeenCalledWith("apr_123", true);
  });
});
