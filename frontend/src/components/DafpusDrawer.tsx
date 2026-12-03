import { useState, type FormEvent } from "react";
import { BookOpen, Download, Plus, Quote } from "lucide-react";
import { usePermissions } from "../context/PermissionContext";
import type { CitationStyle, DafpusBuildResult, LibraryItem } from "../types/domain";

export interface DafpusDrawerProps {
  dafpus: DafpusBuildResult | null;
  library: LibraryItem[];
  style: CitationStyle;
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

export function DafpusDrawer({
  dafpus,
  library,
  style,
  onChangeStyle,
  onInsertCite,
  onAddManualReference,
  onExportZip,
}: DafpusDrawerProps) {
  const { canMutate } = usePermissions();
  const canWrite = canMutate("files.write");
  const [tab, setTab] = useState<"formatted" | "bibtex" | "library">("formatted");
  const [showAddRef, setShowAddRef] = useState(false);
  const [refTitle, setRefTitle] = useState("");
  const [refAuthor, setRefAuthor] = useState("");
  const [refYear, setRefYear] = useState("2025");
  const [refVenue, setRefVenue] = useState("");
  const [refDoi, setRefDoi] = useState("");

  const handleAddRef = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!refTitle.trim()) return;
    const parsedYear = /^\d{4}$/.test(refYear.trim()) ? Number(refYear.trim()) : null;
    const authors = refAuthor
      .split(";")
      .map((s) => s.trim())
      .filter(Boolean);
    await onAddManualReference({
      title: refTitle.trim(),
      authors,
      year: parsedYear,
      venue: refVenue.trim(),
      doi: refDoi.trim() || null,
    });
    setRefTitle("");
    setRefAuthor("");
    setRefVenue("");
    setRefDoi("");
    setShowAddRef(false);
    setTab("library");
  };

  const citedCount = dafpus?.cited_items.length ?? 0;
  const uncitedCount = dafpus?.uncited_keys.length ?? 0;
  const missingCount = dafpus?.missing_keys.length ?? 0;

  return (
    <div className="panel-root" data-testid="dafpus-drawer">
      <div className="panel-header">
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <BookOpen size={15} />
          <h2 className="panel-title">Strict Auto-Dafpus</h2>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <select
            aria-label="Citation Style"
            className="select-input"
            value={style}
            onChange={(e) => onChangeStyle(e.target.value as CitationStyle)}
          >
            <option value="apa7">APA 7+</option>
            <option value="ieee">IEEE</option>
            <option value="chicago">Chicago</option>
            <option value="harvard">Harvard</option>
          </select>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void onExportZip()}
            title="Unduh paket naskah .zip beserta references.bib Strict Cited-Only"
          >
            <Download size={13} />
            <span>.zip</span>
          </button>
        </div>
      </div>

      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: 6,
          padding: "8px 12px 0",
        }}
      >
        <span className="badge ok">Cited: {citedCount}</span>
        <span className="badge">Uncited (dikecualikan): {uncitedCount}</span>
        {missingCount > 0 && (
          <span className="badge danger">Missing: {missingCount}</span>
        )}
      </div>

      <div className="dafpus-tabs">
        <button
          type="button"
          className={`dafpus-tab ${tab === "formatted" ? "active" : ""}`}
          onClick={() => setTab("formatted")}
        >
          Daftar Pustaka ({citedCount})
        </button>
        <button
          type="button"
          className={`dafpus-tab ${tab === "bibtex" ? "active" : ""}`}
          onClick={() => setTab("bibtex")}
        >
          references.bib
        </button>
        <button
          type="button"
          className={`dafpus-tab ${tab === "library" ? "active" : ""}`}
          onClick={() => setTab("library")}
        >
          Library ({library.length})
        </button>
      </div>

      <div className="panel-body">
        {tab === "formatted" && (
          <>
            {missingCount > 0 && dafpus && (
              <div className="ref-item" style={{ borderColor: "var(--danger)" }}>
                <strong style={{ color: "var(--danger)" }}>Key sitasi tidak ditemukan:</strong>{" "}
                {dafpus.missing_keys.map((k) => (
                  <code key={k} style={{ marginRight: 6 }}>
                    {k}
                  </code>
                ))}
              </div>
            )}

            {dafpus && dafpus.formatted_entries.length > 0 ? (
              dafpus.formatted_entries.map((entry, idx) => (
                <div key={idx} className="ref-item">
                  {entry}
                </div>
              ))
            ) : (
              <div className="ref-item" style={{ color: "var(--text-muted)" }}>
                Belum ada sitasi aktif di naskah. Sisipkan <code>\cite&#123;key&#125;</code> dari tab{" "}
                <strong>Library</strong> — item yang belum dikutip tidak akan pernah bocor ke Daftar Pustaka.
              </div>
            )}
          </>
        )}

        {tab === "bibtex" && (
          <pre className="code-block">
            {dafpus?.bibtex || "% Strict Cited-Only references.bib kosong (belum ada \\cite{})."}
          </pre>
        )}

        {tab === "library" && (
          <>
            <div style={{ marginBottom: 8 }}>
              <button
                type="button"
                className="btn"
                disabled={!canWrite}
                onClick={() => setShowAddRef((v) => !v)}
              >
                <Plus size={13} />
                <span>Tambah Referensi Manual</span>
              </button>
            </div>

            {showAddRef && (
              <form className="add-form" onSubmit={(e) => void handleAddRef(e)}>
                <input
                  className="text-input"
                  placeholder="Judul paper / buku"
                  value={refTitle}
                  onChange={(e) => setRefTitle(e.target.value)}
                  required
                />
                <input
                  className="text-input"
                  placeholder="Penulis (pisahkan dengan ; mis. Budi Santoso; Ani Wijaya)"
                  value={refAuthor}
                  onChange={(e) => setRefAuthor(e.target.value)}
                />
                <div style={{ display: "flex", gap: 6 }}>
                  <input
                    className="text-input"
                    style={{ width: 92 }}
                    placeholder="Tahun"
                    value={refYear}
                    onChange={(e) => setRefYear(e.target.value)}
                  />
                  <input
                    className="text-input"
                    style={{ flex: 1 }}
                    placeholder="Jurnal / Penerbit"
                    value={refVenue}
                    onChange={(e) => setRefVenue(e.target.value)}
                  />
                </div>
                <input
                  className="text-input"
                  placeholder="DOI opsional (kosongkan untuk non-DOI deterministic key)"
                  value={refDoi}
                  onChange={(e) => setRefDoi(e.target.value)}
                />
                <div style={{ display: "flex", gap: 6 }}>
                  <button type="submit" className="btn btn-primary">
                    Tambahkan ke Library
                  </button>
                  <button type="button" className="btn" onClick={() => setShowAddRef(false)}>
                    Batal
                  </button>
                </div>
              </form>
            )}

            {library.length === 0 ? (
              <div className="ref-item" style={{ color: "var(--text-muted)" }}>
                Library masih kosong. Tambahkan referensi manual atau impor via OpenAlex / Zotero / PDF.
              </div>
            ) : (
              library.map((item) => {
                const isCited = Boolean(
                  dafpus?.cited_items.some((c) => c.cite_key === item.cite_key),
                );
                return (
                  <div key={item.id} className="ref-item">
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 6,
                        marginBottom: 4,
                      }}
                    >
                      <code>{item.cite_key}</code>
                      <div style={{ display: "flex", gap: 5, alignItems: "center" }}>
                        <span className={`badge ${isCited ? "ok" : ""}`}>
                          {isCited ? "Cited" : "Uncited"}
                        </span>
                        <button
                          type="button"
                          className="btn"
                          style={{ padding: "2px 7px", fontSize: "0.74rem" }}
                          disabled={!canWrite}
                          onClick={() => onInsertCite(item.cite_key)}
                        >
                          <Quote size={11} />
                          <span>Cite</span>
                        </button>
                      </div>
                    </div>
                    <div style={{ fontWeight: 600 }}>{item.title}</div>
                    <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                      {item.authors.join(", ") || "Anonim"} · {item.year ?? "n.d."}{" "}
                      {item.venue ? `· ${item.venue}` : ""}
                    </div>
                  </div>
                );
              })
            )}
          </>
        )}
      </div>
    </div>
  );
}
