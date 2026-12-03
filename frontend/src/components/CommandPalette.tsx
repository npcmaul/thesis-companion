import { useState } from "react";
import { Command, X } from "lucide-react";

export interface PaletteAction {
  id: string;
  label: string;
  shortcut?: string;
  run: () => void;
}

export interface CommandPaletteProps {
  open: boolean;
  actions: PaletteAction[];
  onClose: () => void;
}

export function CommandPalette({ open, actions, onClose }: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  if (!open) return null;

  const q = query.trim().toLowerCase();
  const filtered = actions.filter((a) => !q || a.label.toLowerCase().includes(q));

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Command Palette"
      onClick={onClose}
    >
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Command size={16} color="var(--accent)" />
            <h3>Command Palette</h3>
          </div>
          <button type="button" className="btn btn-icon" onClick={onClose} aria-label="Tutup">
            <X size={15} />
          </button>
        </div>

        <div className="modal-body">
          <input
            className="text-input"
            placeholder="Ketik perintah (tema, mode, undo, export .zip)..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            autoFocus
          />
          {filtered.map((action) => (
            <button
              key={action.id}
              type="button"
              className="palette-item"
              onClick={() => {
                action.run();
                setQuery("");
                onClose();
              }}
            >
              <span>{action.label}</span>
              {action.shortcut && <span className="badge">{action.shortcut}</span>}
            </button>
          ))}
          {filtered.length === 0 && (
            <div style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
              Tidak ada perintah yang cocok.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
