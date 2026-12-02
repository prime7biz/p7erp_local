import { useState } from "react";
import type { AiKnowledgeDocumentResponse } from "@/api/client";

interface Props {
  disabled?: boolean;
  tenantDocuments: AiKnowledgeDocumentResponse[];
  onUpload: (input: {
    title: string;
    body: string;
    doc_type: string;
  }) => Promise<boolean>;
  onUploadFile?: (input: { file: File; title: string; doc_type: string }) => Promise<boolean>;
  onDeactivate: (documentId: number) => Promise<boolean>;
}

const DOC_TYPES = [
  { value: "sop", label: "SOP" },
  { value: "manual", label: "Manual" },
  { value: "policy", label: "Policy" },
  { value: "buyer_requirement", label: "Buyer requirement" },
  { value: "custom", label: "Custom" },
];

export function AiKnowledgeUploadPanel({ disabled, tenantDocuments, onUpload, onUploadFile, onDeactivate }: Props) {
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [docType, setDocType] = useState("sop");
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    if (!title.trim() || body.trim().length < 20) return;
    setSaving(true);
    try {
      const ok = await onUpload({ title: title.trim(), body: body.trim(), doc_type: docType });
      if (ok) {
        setTitle("");
        setBody("");
      }
    } finally {
      setSaving(false);
    }
  };

  const submitFile = async (file: File | null) => {
    if (!file || !onUploadFile) return;
    setSaving(true);
    try {
      const ok = await onUploadFile({
        file,
        title: title.trim() || file.name.replace(/\.(txt|md|markdown)$/i, ""),
        doc_type: docType,
      });
      if (ok) setTitle("");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-xl border border-border bg-surface-raised p-4">
      <h2 className="mb-2 text-sm font-semibold text-text-primary">Upload company document</h2>
      <p className="mb-2 text-xs text-text-muted">
        Paste an SOP or policy, or upload a .txt / .md / .pdf file. It stays in your company only and Document Q&amp;A can search it. Scanned image-only PDFs are not supported.
      </p>
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder="Title"
        className="mb-2 w-full rounded-md border border-border px-3 py-2 text-sm outline-none focus:border-focus-ring"
        disabled={disabled || saving}
      />
      <select
        value={docType}
        onChange={(e) => setDocType(e.target.value)}
        className="mb-2 w-full rounded-md border border-border px-3 py-2 text-sm outline-none focus:border-focus-ring"
        disabled={disabled || saving}
      >
        {DOC_TYPES.map((t) => (
          <option key={t.value} value={t.value}>
            {t.label}
          </option>
        ))}
      </select>
      <textarea
        value={body}
        onChange={(e) => setBody(e.target.value)}
        rows={5}
        placeholder="Paste the document text (at least 20 characters)…"
        className="w-full rounded-md border border-border px-3 py-2 text-sm outline-none focus:border-focus-ring"
        disabled={disabled || saving}
      />
      <button
        type="button"
        onClick={() => void submit()}
        disabled={disabled || saving || !title.trim() || body.trim().length < 20}
        className="mt-2 w-full rounded-md bg-primary px-3 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:bg-surface-subtle"
      >
        {saving ? "Saving…" : "Save to knowledge base"}
      </button>
      {onUploadFile ? (
        <label className="mt-2 block text-xs text-text-muted">
          Or choose a .txt / .md / .pdf file
          <input
            type="file"
            accept=".txt,.md,.markdown,.pdf,text/plain,text/markdown,application/pdf"
            className="mt-1 block w-full text-xs"
            disabled={disabled || saving}
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              e.target.value = "";
              void submitFile(f);
            }}
          />
        </label>
      ) : null}
      {tenantDocuments.length > 0 ? (
        <ul className="mt-3 space-y-1.5">
          {tenantDocuments.slice(0, 8).map((doc) => (
            <li
              key={doc.id}
              className="flex items-center justify-between gap-2 rounded border border-border bg-surface-subtle px-2 py-1.5 text-[11px] text-text-secondary"
            >
              <span className="min-w-0 truncate">
                <span className="font-semibold text-text-primary">{doc.title}</span>{" "}
                <span className="text-text-muted">({doc.document_code})</span>
              </span>
              <button
                type="button"
                className="shrink-0 text-status-danger-foreground underline disabled:opacity-50"
                disabled={disabled || saving}
                onClick={() => void onDeactivate(doc.id)}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-[11px] text-text-muted">No company documents uploaded yet.</p>
      )}
    </div>
  );
}
