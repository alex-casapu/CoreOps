"use client";

/**
 * Shared in-app document viewer.
 *
 * Renders a generated document inside a full-screen modal overlay: PDF/images in
 * an iframe, markdown with the chat renderer, plain text in a <pre>, and a
 * download fallback for formats the browser can't show (docx/pptx). Bytes are
 * fetched with the Bearer token and turned into a Blob URL — never a bare
 * navigation (which would not carry auth).
 *
 * Used by both the chat thread (inline document card) and the Documenti page.
 */

import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { toast } from "sonner";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

export type ViewerDoc = {
  id: string;
  filename: string;
  mime_type: string;
  title: string;
};

export const DOC_EXT_COLORS: Record<string, string> = {
  PPTX: "bg-orange-900/40 text-orange-300",
  DOCX: "bg-sky-900/40 text-sky-300",
  PDF: "bg-red-900/40 text-red-300",
  MD: "bg-zinc-700 text-zinc-300",
  HTML: "bg-emerald-900/40 text-emerald-300",
};

export const DOC_ICON: Record<string, string> = {
  PPTX: "📊",
  DOCX: "📝",
  PDF: "📄",
  MD: "🗒️",
  HTML: "🌐",
};

/** Formats that can be rendered directly inside the browser. */
export function previewKind(mime: string, ext: string): "html" | "pdf" | "text" | "image" | "none" {
  // HTML is rendered LIVE (the page actually runs) — checked before the generic
  // text/* branch since its mime is text/html.
  if (mime.includes("html") || ext === "HTML" || ext === "HTM") return "html";
  if (mime.includes("pdf") || ext === "PDF") return "pdf";
  if (ext === "MD" || mime.startsWith("text/")) return "text";
  if (mime.startsWith("image/")) return "image";
  return "none";
}

export function docExt(filename: string): string {
  return (filename.split(".").pop() ?? "FILE").toUpperCase();
}

/** Fetch a document's bytes (auth) and trigger a client-side download. */
export async function downloadDoc(doc: ViewerDoc, token: string): Promise<void> {
  const res = await fetch(`${BACKEND_URL}/api/documents/${doc.id}/download`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = doc.filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/**
 * Open an HTML document in a NEW browser tab, live (no download).
 *
 * Safety: we never navigate the tab straight to the document. We open our own
 * minimal shell tab and drop the untrusted HTML into a sandboxed <iframe>
 * (sandbox WITHOUT allow-same-origin → opaque origin). So the generated page
 * runs, but cannot read the app's token/cookies/localStorage. srcdoc is set as a
 * DOM property, so no attribute-escaping is needed even for large documents.
 */
export async function openHtmlDocInTab(doc: ViewerDoc, token: string): Promise<void> {
  const res = await fetch(`${BACKEND_URL}/api/documents/${doc.id}/download`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const html = await res.text();

  const win = window.open("", "_blank");
  if (!win) throw new Error("popup-blocked");
  win.document.title = doc.filename;
  const body = win.document.body;
  body.style.margin = "0";
  const iframe = win.document.createElement("iframe");
  iframe.setAttribute("sandbox", "allow-scripts allow-forms allow-modals allow-popups");
  iframe.style.cssText = "border:0;position:fixed;inset:0;width:100%;height:100%";
  iframe.srcdoc = html;
  body.appendChild(iframe);
}

export function DocumentViewerModal({
  doc,
  token,
  onClose,
}: {
  doc: ViewerDoc;
  token: string;
  onClose: () => void;
}) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const ext = docExt(doc.filename);
  const kind = previewKind(doc.mime_type, ext);

  // Close on Escape.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // Load the bytes once.
  useEffect(() => {
    let cancelled = false;
    let createdUrl: string | null = null;
    (async () => {
      try {
        const res = await fetch(`${BACKEND_URL}/api/documents/${doc.id}/download`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const blob = await res.blob();
        if (cancelled) return;
        if (kind === "text" || kind === "html") {
          // HTML is fed to a sandboxed iframe via srcDoc (runs isolated); text
          // is rendered as markdown.
          setText(await blob.text());
        } else if (kind === "pdf" || kind === "image") {
          createdUrl = URL.createObjectURL(blob);
          setBlobUrl(createdUrl);
        }
      } catch {
        if (!cancelled) setError("Impossibile caricare il documento.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [doc.id, token, kind]);

  async function handleDownload() {
    try {
      await downloadDoc(doc, token);
    } catch {
      toast.error("Errore nel download");
    }
  }

  async function handleOpenInTab() {
    try {
      await openHtmlDocInTab(doc, token);
    } catch (e) {
      toast.error(
        e instanceof Error && e.message === "popup-blocked"
          ? "Popup bloccato: consenti i popup per aprirla in una nuova scheda."
          : "Impossibile aprire la pagina.",
      );
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      {/* Backdrop: real button so it's keyboard-accessible; Escape also closes. */}
      <button
        type="button"
        aria-label="Chiudi"
        onClick={onClose}
        className="absolute inset-0 bg-black/70 backdrop-blur-sm"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={doc.title}
        className="relative flex h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-zinc-700 bg-zinc-900 shadow-2xl"
      >
        {/* Header */}
        <div className="flex items-center gap-3 border-b border-zinc-800 px-4 py-3">
          <span className="text-lg" aria-hidden="true">
            {DOC_ICON[ext] ?? "📎"}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium text-zinc-100">{doc.title}</p>
            <p className="truncate text-[11px] text-zinc-500">{doc.filename}</p>
          </div>
          {kind === "html" && (
            <button
              type="button"
              onClick={handleOpenInTab}
              className="rounded-lg border border-emerald-700 px-3 py-1 text-xs font-medium text-emerald-300 hover:border-emerald-500"
            >
              ↗ Apri in nuova scheda
            </button>
          )}
          <button
            type="button"
            onClick={handleDownload}
            className="rounded-lg border border-zinc-700 px-3 py-1 text-xs font-medium text-zinc-300 hover:border-zinc-500"
          >
            ⬇ Scarica
          </button>
          <button
            type="button"
            onClick={onClose}
            className="text-zinc-500 hover:text-zinc-200"
            aria-label="Chiudi"
          >
            ✕
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-auto bg-zinc-950">
          {loading ? (
            <p className="p-6 text-sm text-zinc-500">Caricamento…</p>
          ) : error ? (
            <p className="p-6 text-sm text-red-400">{error}</p>
          ) : kind === "html" && text !== null ? (
            // Live render, isolated: sandbox WITHOUT allow-same-origin gives the
            // page an opaque origin so its scripts can't reach the app's token,
            // cookies or DOM. allow-scripts/forms/modals let the app work.
            <iframe
              title={doc.title}
              srcDoc={text}
              sandbox="allow-scripts allow-forms allow-modals allow-popups"
              className="h-full w-full bg-white"
            />
          ) : (kind === "pdf" || kind === "image") && blobUrl ? (
            <iframe title={doc.title} src={blobUrl} className="h-full w-full bg-white" />
          ) : kind === "text" && text !== null ? (
            <div className="prose prose-sm prose-invert mx-auto max-w-3xl px-6 py-6">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>
            </div>
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
              <p className="text-3xl">{DOC_ICON[ext] ?? "📎"}</p>
              <p className="text-sm text-zinc-400">
                Questo formato ({ext}) non si può visualizzare nel browser.
              </p>
              <button
                type="button"
                onClick={handleDownload}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
              >
                ⬇ Scarica per aprirlo
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
