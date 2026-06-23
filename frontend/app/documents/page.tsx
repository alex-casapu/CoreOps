"use client";

/**
 * Documents page — lists the files the agent generated for the user
 * (PowerPoint, Word, PDF, Markdown) and lets them download or delete each one.
 *
 * Download goes through an authenticated endpoint, so we fetch the bytes with
 * the Bearer token and trigger a client-side save rather than using a plain
 * <a href> (which would not carry auth). Backend: /api/documents.
 */

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { DocumentViewerModal, downloadDoc } from "@/components/document-viewer";
import { useSession } from "@/lib/auth-client";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

type Doc = {
  id: string;
  filename: string;
  mime_type: string;
  title: string;
  created_at: string;
};

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString("it-IT", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function extLabel(filename: string): string {
  const ext = filename.split(".").pop()?.toUpperCase() ?? "FILE";
  return ext;
}

const EXT_COLORS: Record<string, string> = {
  PPTX: "bg-orange-900/40 text-orange-300",
  DOCX: "bg-sky-900/40 text-sky-300",
  PDF: "bg-red-900/40 text-red-300",
  MD: "bg-zinc-700 text-zinc-300",
};

function DocRow({
  doc,
  token,
  onDeleted,
}: {
  doc: Doc;
  token: string;
  onDeleted: (id: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [viewerOpen, setViewerOpen] = useState(false);

  async function handleDownload() {
    setBusy(true);
    try {
      await downloadDoc(doc, token);
    } catch {
      toast.error("Errore nel download");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (!confirm(`Eliminare "${doc.filename}"?`)) return;
    setBusy(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/documents/${doc.id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error();
      onDeleted(doc.id);
      toast.success("Documento eliminato");
    } catch {
      toast.error("Errore nell'eliminazione");
    } finally {
      setBusy(false);
    }
  }

  const ext = extLabel(doc.filename);
  const color = EXT_COLORS[ext] ?? "bg-zinc-700 text-zinc-300";

  return (
    <div className="flex items-center justify-between gap-4 px-4 py-3">
      <button
        type="button"
        onClick={() => setViewerOpen(true)}
        className="flex min-w-0 flex-1 items-center gap-3 text-left"
        title="Apri in Caro"
      >
        <span className={`shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold ${color}`}>
          {ext}
        </span>
        <div className="min-w-0">
          <p className="truncate text-sm text-zinc-100">{doc.title}</p>
          <p className="truncate text-xs text-zinc-600">
            {doc.filename} · {formatDate(doc.created_at)}
          </p>
        </div>
      </button>
      <div className="flex shrink-0 items-center gap-3">
        <button
          type="button"
          onClick={() => setViewerOpen(true)}
          className="text-xs text-indigo-400 hover:text-indigo-300"
        >
          Apri
        </button>
        <button
          type="button"
          onClick={handleDownload}
          disabled={busy}
          className="text-xs text-zinc-300 hover:text-zinc-100 disabled:opacity-50"
        >
          Scarica
        </button>
        <button
          type="button"
          onClick={handleDelete}
          disabled={busy}
          className="text-xs text-red-400 hover:text-red-300 disabled:opacity-50"
        >
          Elimina
        </button>
      </div>
      {viewerOpen && (
        <DocumentViewerModal doc={doc} token={token} onClose={() => setViewerOpen(false)} />
      )}
    </div>
  );
}

export default function DocumentsPage() {
  const router = useRouter();
  const { data: session, isPending } = useSession();
  const [docs, setDocs] = useState<Doc[]>([]);
  const [loading, setLoading] = useState(true);

  const token = session?.session?.token ?? "";

  useEffect(() => {
    if (!isPending && !session) router.push("/login");
  }, [isPending, session, router]);

  useEffect(() => {
    if (!token) return;
    async function load() {
      const res = await fetch(`${BACKEND_URL}/api/documents`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) setDocs(await res.json());
      setLoading(false);
    }
    load().catch(() => setLoading(false));
  }, [token]);

  if (isPending || loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-zinc-950 text-zinc-400">
        Caricamento…
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-zinc-950 px-4 py-10 text-zinc-50">
      <div className="mx-auto max-w-2xl space-y-8">
        <button
          type="button"
          onClick={() => router.push("/home")}
          className="flex items-center gap-1.5 text-sm text-zinc-400 hover:text-zinc-100"
        >
          <span aria-hidden="true">←</span> Indietro
        </button>
        <div>
          <h1 className="text-2xl font-bold">I miei documenti</h1>
          <p className="mt-1 text-sm text-zinc-400">
            Documenti che Caro ha creato per te. Chiedi in chat di prepararne uno (presentazione,
            Word, PDF o nota).
          </p>
        </div>

        {docs.length === 0 ? (
          <p className="text-sm text-zinc-500">
            Nessun documento ancora. Prova: "Prepara una presentazione su…".
          </p>
        ) : (
          <div className="divide-y divide-zinc-800 rounded-xl border border-zinc-800">
            {docs.map((doc) => (
              <DocRow
                key={doc.id}
                doc={doc}
                token={token}
                onDeleted={(id) => setDocs((prev) => prev.filter((d) => d.id !== id))}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
