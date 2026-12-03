import { Check, History, ShieldAlert, X } from "lucide-react";
import type { AuditEntry, Checkpoint, PendingApproval } from "../types/domain";

export interface ApprovalModalProps {
  open: boolean;
  approvals: PendingApproval[];
  onResolve: (approvalId: string, approve: boolean) => Promise<void>;
  onClose: () => void;
}

export function ApprovalModal({
  open,
  approvals,
  onResolve,
  onClose,
}: ApprovalModalProps) {
  if (!open) return null;
  const pending = approvals.filter((a) => a.status === "pending");

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Pending Approvals">
      <div className="modal-card">
        <div className="modal-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <ShieldAlert size={17} color="var(--warn)" />
            <h3>Pending Approvals ({pending.length})</h3>
          </div>
          <button type="button" className="btn btn-icon" onClick={onClose} aria-label="Tutup">
            <X size={15} />
          </button>
        </div>

        <div className="modal-body">
          {pending.length === 0 ? (
            <div className="ref-item" style={{ color: "var(--text-muted)" }}>
              Tidak ada permintaan mutasi yang menunggu persetujuan.
            </div>
          ) : (
            pending.map((apr) => (
              <div key={apr.approval_id} className="ref-item">
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                    marginBottom: 6,
                  }}
                >
                  <div>
                    <strong>{apr.envelope.command}</strong>{" "}
                    <span className="badge warn">{apr.capability_group}</span>
                  </div>
                  <span style={{ fontSize: "0.73rem", color: "var(--text-muted)" }}>
                    {apr.approval_id}
                  </span>
                </div>
                <p style={{ margin: "0 0 8px", fontSize: "0.8rem", color: "var(--text-secondary)" }}>
                  {apr.envelope.rationale || "Tanpa catatan"}
                </p>
                <pre className="code-block" style={{ marginBottom: 10 }}>
                  {JSON.stringify(apr.diff_preview, null, 2)}
                </pre>
                <div style={{ display: "flex", gap: 8 }}>
                  <button
                    type="button"
                    className="btn btn-ok"
                    onClick={() => void onResolve(apr.approval_id, true)}
                  >
                    <Check size={14} />
                    <span>Approve &amp; Execute</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger"
                    onClick={() => void onResolve(apr.approval_id, false)}
                  >
                    <X size={14} />
                    <span>Reject</span>
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

export interface HistoryModalProps {
  open: boolean;
  checkpoints: Checkpoint[];
  auditLogs: AuditEntry[];
  isReadOnly: boolean;
  onUndo: (checkpointId: string) => Promise<void>;
  onClose: () => void;
}

export function HistoryModal({
  open,
  checkpoints,
  auditLogs,
  isReadOnly,
  onUndo,
  onClose,
}: HistoryModalProps) {
  if (!open) return null;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Checkpoints and Audit">
      <div className="modal-card">
        <div className="modal-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <History size={17} color="var(--accent)" />
            <h3>Checkpoints ({checkpoints.length}) &amp; Audit Trail ({auditLogs.length})</h3>
          </div>
          <button type="button" className="btn btn-icon" onClick={onClose} aria-label="Tutup">
            <X size={15} />
          </button>
        </div>

        <div className="modal-body">
          <h4 style={{ margin: 0, fontSize: "0.84rem" }}>Auto-Checkpoints (1-Click Undo)</h4>
          {checkpoints.length === 0 ? (
            <div className="ref-item" style={{ color: "var(--text-muted)" }}>
              Belum ada checkpoint tersimpan.
            </div>
          ) : (
            [...checkpoints].reverse().map((cp) => (
              <div
                key={cp.id}
                className="ref-item"
                style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}
              >
                <div>
                  <div>
                    <code>{cp.id}</code>{" "}
                    {cp.capability_group && <span className="badge">{cp.capability_group}</span>}
                  </div>
                  <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                    Command: {cp.command_id}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn"
                  disabled={isReadOnly}
                  onClick={() => void onUndo(cp.id)}
                >
                  Restore
                </button>
              </div>
            ))
          )}

          <h4 style={{ margin: "8px 0 0", fontSize: "0.84rem" }}>Audit Trail</h4>
          {auditLogs.length === 0 ? (
            <div className="ref-item" style={{ color: "var(--text-muted)" }}>
              Belum ada catatan audit.
            </div>
          ) : (
            [...auditLogs].reverse().slice(0, 20).map((entry) => (
              <div key={entry.id} className="ref-item">
                <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                  <strong>{entry.command}</strong>
                  <span
                    className={`badge ${
                      entry.decision === "executed"
                        ? "ok"
                        : entry.decision === "denied"
                          ? "danger"
                          : "warn"
                    }`}
                  >
                    {entry.decision}
                  </span>
                </div>
                <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                  {entry.actor} · {entry.effective_mode} · {entry.reason}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
