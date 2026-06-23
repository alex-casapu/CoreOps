"use client";

/**
 * Chat conversation page — real-time WebSocket chat.
 *
 * Client Component because it uses WebSocket (useChat hook).
 * Session token is read from the cookie on the client side via Better Auth's
 * useSession hook so the WS connection can be authenticated.
 */

import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { toast } from "sonner";
import {
  DOC_EXT_COLORS,
  DOC_ICON,
  DocumentViewerModal,
  docExt,
  downloadDoc,
} from "@/components/document-viewer";
import { useSession } from "@/lib/auth-client";
import {
  type AgentAction,
  type ConnectionRequired,
  type DebugFrame,
  type GeneratedDocument,
  type PendingActionPreview,
  useChat,
} from "@/lib/hooks/use-chat";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

/** Slash commands offered by the autocomplete menu when the input starts with "/". */
const SLASH_COMMANDS: { cmd: string; desc: string }[] = [
  { cmd: "/vault", desc: "Apri il Vault (Second Brain)" },
  { cmd: "/documenti", desc: "Apri i tuoi documenti" },
  { cmd: "/home", desc: "Torna alla home" },
  { cmd: "/clear", desc: "Cancella i messaggi di questa chat" },
  { cmd: "/deletemem", desc: "Cancella tutta la memoria che Caro ha su di te" },
  { cmd: "/restart", desc: "Cancella la memoria e rifai l'onboarding" },
];

// ── ConnectionRequiredCard ────────────────────────────────────────────────────

const PROVIDER_META: Record<string, { label: string; bg: string }> = {
  gmail: { label: "Gmail", bg: "bg-red-600 hover:bg-red-500" },
  gcal: { label: "Google Calendar", bg: "bg-green-700 hover:bg-green-600" },
  outlook: { label: "Outlook / Teams", bg: "bg-blue-600 hover:bg-blue-500" },
  imap: { label: "IMAP (altro)", bg: "bg-zinc-600 hover:bg-zinc-500" },
  slack: { label: "Slack", bg: "bg-yellow-600 hover:bg-yellow-500" },
  composio_github: { label: "GitHub", bg: "bg-zinc-800 hover:bg-zinc-700" },
  composio_notion: { label: "Notion", bg: "bg-stone-700 hover:bg-stone-600" },
  composio_linear: { label: "Linear", bg: "bg-violet-700 hover:bg-violet-600" },
  composio_jira: { label: "Jira", bg: "bg-blue-700 hover:bg-blue-600" },
  composio_asana: { label: "Asana", bg: "bg-pink-700 hover:bg-pink-600" },
  composio_hubspot: { label: "HubSpot", bg: "bg-orange-600 hover:bg-orange-500" },
  composio_googledrive: { label: "Google Drive", bg: "bg-yellow-700 hover:bg-yellow-600" },
  composio_airtable: { label: "Airtable", bg: "bg-teal-700 hover:bg-teal-600" },
};

/**
 * Inline "Connect your account" card shown directly in the chat thread.
 *
 * OAuth providers open a popup; on successful OAuth the popup posts a message
 * back to this window, which triggers `onConnected`. IMAP redirects to the
 * dedicated settings page (requires a form).
 */
function ConnectionRequiredCard({
  cr,
  token,
  onConnected,
}: {
  cr: ConnectionRequired;
  token: string;
  onConnected: () => void;
}) {
  const [connecting, setConnecting] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [providerError, setProviderError] = useState<Record<string, string>>({});

  // Listen for postMessage from the OAuth popup / settings page
  useEffect(() => {
    function onMessage(e: MessageEvent) {
      if (
        e.data &&
        typeof e.data === "object" &&
        e.data.type === "connector_connected" &&
        cr.providers.includes(e.data.provider as string)
      ) {
        setDone(true);
        setConnecting(null);
        onConnected();
      }
    }
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [cr.providers, onConnected]);

  async function connectOAuth(provider: string) {
    setConnecting(provider);
    setProviderError((prev) => ({ ...prev, [provider]: "" }));
    try {
      let url: string;

      // Composio: redirect_url is pre-computed by the backend — open it directly.
      if (cr.redirect_url && provider.startsWith("composio_")) {
        url = cr.redirect_url;
      } else {
        const res = await fetch(`${BACKEND_URL}/api/connectors/${provider}/authorize`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
          let detail = `Errore ${res.status}`;
          try {
            const body = (await res.json()) as { detail?: string };
            if (body.detail) detail = body.detail;
          } catch {
            /* ignore */
          }
          const msg =
            res.status === 503
              ? `${PROVIDER_META[provider]?.label ?? provider} non è ancora configurato su questo server.`
              : detail;
          setProviderError((prev) => ({ ...prev, [provider]: msg }));
          setConnecting(null);
          return;
        }
        ({ url } = (await res.json()) as { url: string });
      }

      // Open OAuth in a popup so the user stays in the chat
      const popup = window.open(
        url,
        "cos_oauth",
        "width=520,height=660,left=200,top=80,scrollbars=yes",
      );
      if (!popup) {
        window.location.href = url;
      }
    } catch {
      setProviderError((prev) => ({ ...prev, [provider]: "Connessione al server fallita." }));
      setConnecting(null);
    }
  }

  if (done) {
    return (
      <div className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-800/40 bg-emerald-950/30 px-4 py-3 text-sm text-emerald-300">
        <span aria-hidden="true">✓</span>
        <span>Connesso — riprovo la tua richiesta…</span>
      </div>
    );
  }

  const categoryLabels: Record<string, string> = {
    email: "email",
    calendar: "calendario",
    messaging: "messaggistica",
  };

  return (
    <div className="mt-3 rounded-xl border border-zinc-700/50 bg-zinc-900/80 p-4">
      <p className="mb-1 text-[11px] font-semibold uppercase tracking-widest text-zinc-500">
        Connetti il tuo {categoryLabels[cr.category] ?? cr.category}
      </p>
      <p className="mb-3 text-xs text-zinc-400">
        Scegli il provider e autorizza Caro — ci vorrà meno di un minuto.
      </p>
      <div className="flex flex-wrap gap-2">
        {cr.providers.map((p) => {
          const meta = PROVIDER_META[p] ?? { label: p, bg: "bg-zinc-700 hover:bg-zinc-600" };
          const isImap = p === "imap";
          const err = providerError[p];
          return (
            <div key={p} className="flex flex-col gap-1">
              <button
                type="button"
                disabled={!!connecting}
                onClick={() => {
                  if (isImap) {
                    // IMAP requires a form — open settings page in new tab
                    window.open("/settings/connectors", "_blank");
                  } else {
                    void connectOAuth(p);
                  }
                }}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium text-white transition-all ${meta.bg} disabled:cursor-not-allowed disabled:opacity-50`}
              >
                {connecting === p ? "Apertura…" : `Connetti ${meta.label}`}
              </button>
              {err && <p className="text-[11px] text-red-400 max-w-[180px]">{err}</p>}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── PendingActionCard ─────────────────────────────────────────────────────────

/**
 * Compact inline approval card shown inside an assistant message bubble
 * whenever the orchestrator creates a WRITE_EXTERNAL pending action.
 */
function PendingActionCard({ action, token }: { action: PendingActionPreview; token: string }) {
  const [editing, setEditing] = useState(false);
  const [editedPayload, setEditedPayload] = useState(JSON.stringify(action.payload, null, 2));
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);
  const [doneLabel, setDoneLabel] = useState("");

  const headers = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  };

  if (done) {
    return (
      <div className="mt-2 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs text-zinc-500">
        {doneLabel}
      </div>
    );
  }

  async function approve() {
    setLoading(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/actions/${action.action_id}/approve`, {
        method: "POST",
        headers,
      });
      if (!res.ok) throw new Error(await res.text());
      toast.success("Azione approvata ed eseguita");
      setDoneLabel("✓ Approvata ed eseguita");
      setDone(true);
    } catch {
      toast.error("Errore nell'approvazione");
    } finally {
      setLoading(false);
    }
  }

  async function editAndApprove() {
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(editedPayload);
    } catch {
      toast.error("JSON non valido");
      return;
    }
    setLoading(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/actions/${action.action_id}/edit-and-approve`, {
        method: "POST",
        headers,
        body: JSON.stringify({ payload: parsed }),
      });
      if (!res.ok) throw new Error(await res.text());
      toast.success("Azione modificata e approvata");
      setDoneLabel("✓ Modificata e approvata");
      setDone(true);
    } catch {
      toast.error("Errore nel salvataggio");
    } finally {
      setLoading(false);
    }
  }

  async function reject() {
    setLoading(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/actions/${action.action_id}/reject`, {
        method: "POST",
        headers,
        body: JSON.stringify({ reason: "Rifiutato dall'utente" }),
      });
      if (!res.ok) throw new Error(await res.text());
      toast.success("Azione rifiutata");
      setDoneLabel("✕ Rifiutata");
      setDone(true);
    } catch {
      toast.error("Errore nel rifiuto");
    } finally {
      setLoading(false);
    }
  }

  const riskColor =
    action.risk_level === "write_external"
      ? "text-amber-300"
      : action.risk_level === "write_internal"
        ? "text-blue-300"
        : "text-zinc-400";

  return (
    <div className="mt-2 rounded-xl border border-zinc-700 bg-zinc-900 p-3 text-sm space-y-2">
      {/* Header */}
      <div className="flex items-center gap-2">
        <span className="font-medium text-zinc-100">
          {action.action_type === "gmail.send_email"
            ? "📧 Invia email"
            : action.action_type === "gmail.compose_draft"
              ? "📝 Salva bozza"
              : action.action_type}
        </span>
        <span className={`text-xs ${riskColor}`}>{action.risk_level.replace("_", " ")}</span>
      </div>

      {/* Key payload fields */}
      {!editing && (
        <div className="space-y-1 text-xs text-zinc-400">
          {!!action.payload.to && (
            <p>
              <span className="text-zinc-500">A:</span>{" "}
              <span className="text-zinc-200">{String(action.payload.to)}</span>
            </p>
          )}
          {!!action.payload.subject && (
            <p>
              <span className="text-zinc-500">Oggetto:</span>{" "}
              <span className="text-zinc-200">{String(action.payload.subject)}</span>
            </p>
          )}
          {!!action.payload.body && (
            <pre className="mt-1 max-h-32 overflow-y-auto rounded bg-zinc-950 px-2 py-1.5 text-zinc-300 whitespace-pre-wrap font-sans">
              {String(action.payload.body)}
            </pre>
          )}
          {Array.isArray(action.payload.attachment_document_ids) &&
            action.payload.attachment_document_ids.length > 0 && (
              <p className="flex items-center gap-1 text-zinc-400">
                <span aria-hidden="true">📎</span>
                {action.payload.attachment_document_ids.length} allegato/i
              </p>
            )}
        </div>
      )}

      {/* Edit mode */}
      {editing && (
        <textarea
          value={editedPayload}
          onChange={(e) => setEditedPayload(e.target.value)}
          rows={8}
          className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-300 font-mono outline-none focus:border-indigo-500"
        />
      )}

      {/* Buttons */}
      <div className="flex gap-2 flex-wrap">
        {!editing ? (
          <>
            <button
              type="button"
              onClick={approve}
              disabled={loading}
              className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {loading ? "…" : "✓ Approva"}
            </button>
            <button
              type="button"
              onClick={() => setEditing(true)}
              disabled={loading}
              className="rounded-lg border border-zinc-700 px-3 py-1 text-xs font-medium text-zinc-300 hover:border-zinc-500"
            >
              ✎ Modifica
            </button>
            <button
              type="button"
              onClick={reject}
              disabled={loading}
              className="rounded-lg px-3 py-1 text-xs font-medium text-red-400 hover:text-red-300"
            >
              ✕ Rifiuta
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              onClick={editAndApprove}
              disabled={loading}
              className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {loading ? "…" : "✓ Salva e approva"}
            </button>
            <button
              type="button"
              onClick={() => {
                setEditing(false);
                setEditedPayload(JSON.stringify(action.payload, null, 2));
              }}
              className="rounded-lg px-3 py-1 text-xs font-medium text-zinc-400 hover:text-zinc-200"
            >
              Annulla
            </button>
          </>
        )}
      </div>
    </div>
  );
}

// ── DocumentCard ──────────────────────────────────────────────────────────────

/**
 * Compact generated-document card shown inside an assistant message.
 *
 * "Apri in Caro" launches the full-screen in-app viewer; "Scarica" saves the file.
 */
function DocumentCard({ doc, token }: { doc: GeneratedDocument; token: string }) {
  const [viewerOpen, setViewerOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const ext = docExt(doc.filename);
  const color = DOC_EXT_COLORS[ext] ?? "bg-zinc-700 text-zinc-300";
  const icon = DOC_ICON[ext] ?? "📎";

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

  return (
    <>
      <button
        type="button"
        onClick={() => setViewerOpen(true)}
        className="mt-2 flex w-full items-center gap-3 rounded-xl border border-zinc-700 bg-zinc-900 px-3 py-2.5 text-left transition-colors hover:border-indigo-500/60 hover:bg-zinc-800/60"
      >
        <span className="text-xl" aria-hidden="true">
          {icon}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-zinc-100">{doc.title}</p>
          <p className="truncate text-[11px] text-zinc-500">
            {doc.filename} · tocca per aprire in Caro
          </p>
        </div>
        <span className={`shrink-0 rounded-md px-2 py-0.5 text-[10px] font-semibold ${color}`}>
          {ext}
        </span>
      </button>

      <div className="mt-1.5 flex items-center gap-2">
        <button
          type="button"
          onClick={() => setViewerOpen(true)}
          className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-500"
        >
          📖 Apri in Caro
        </button>
        <button
          type="button"
          onClick={handleDownload}
          disabled={busy}
          className="rounded-lg border border-zinc-700 px-3 py-1 text-xs font-medium text-zinc-300 hover:border-zinc-500 disabled:opacity-50"
        >
          ⬇ Scarica
        </button>
      </div>

      {viewerOpen && (
        <DocumentViewerModal doc={doc} token={token} onClose={() => setViewerOpen(false)} />
      )}
    </>
  );
}

// ── DebugPanel ────────────────────────────────────────────────────────────────

/**
 * Sliding debug panel — shows every detail passed to the LLM.
 * Activated by ?debug=1 in the URL (stored in localStorage) or by
 * the keyboard shortcut Ctrl+Shift+D.
 *
 * Backend must have DEBUG_LLM_PROMPTS=true for frames to arrive.
 */
function DebugPanel({
  frames,
  onClear,
  onClose,
}: {
  frames: DebugFrame[];
  onClear: () => void;
  onClose: () => void;
}) {
  const [selected, setSelected] = useState(0);
  const [expandedMsg, setExpandedMsg] = useState<number | null>(null);

  const frame = frames[selected] ?? null;

  const ROLE_COLORS: Record<string, string> = {
    system: "text-amber-400",
    user: "text-indigo-400",
    assistant: "text-emerald-400",
  };

  return (
    <div className="fixed inset-y-0 right-0 z-50 flex flex-col w-[480px] max-w-full bg-zinc-950 border-l border-zinc-700 shadow-2xl">
      {/* Header */}
      <div className="flex items-center gap-2 px-4 py-3 border-b border-zinc-800 flex-shrink-0">
        <span className="text-xs font-mono font-bold text-amber-400 bg-amber-400/10 px-2 py-0.5 rounded">
          DEBUG
        </span>
        <span className="text-xs text-zinc-400 flex-1">LLM context inspector</span>
        <button
          type="button"
          onClick={onClear}
          className="text-xs text-zinc-600 hover:text-zinc-300 transition-colors"
        >
          Clear
        </button>
        <button
          type="button"
          onClick={onClose}
          className="text-zinc-600 hover:text-zinc-200 transition-colors ml-1"
          aria-label="Chiudi"
        >
          ✕
        </button>
      </div>

      {frames.length === 0 ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center px-6">
          <p className="text-2xl">🔍</p>
          <p className="text-sm font-medium text-zinc-400">In attesa di frame...</p>
          <p className="text-xs text-zinc-600 leading-relaxed">
            Assicurati che il backend abbia{" "}
            <code className="text-amber-400 bg-zinc-900 px-1 rounded">DEBUG_LLM_PROMPTS=true</code>{" "}
            nel file .env e sia stato riavviato.
          </p>
        </div>
      ) : (
        <>
          {/* Frame selector */}
          <div className="flex gap-1 px-3 py-2 border-b border-zinc-800 overflow-x-auto flex-shrink-0">
            {frames.map((f, i) => (
              <button
                key={f.id}
                type="button"
                onClick={() => {
                  setSelected(i);
                  setExpandedMsg(null);
                }}
                className={`flex-shrink-0 text-[10px] font-mono rounded px-2 py-1 transition-colors ${
                  i === selected
                    ? "bg-indigo-500/20 text-indigo-400 border border-indigo-500/40"
                    : "bg-zinc-900 text-zinc-500 border border-zinc-800 hover:text-zinc-300"
                }`}
              >
                #{frames.length - i} {f.intent ?? "general"}
              </button>
            ))}
          </div>

          {/* Frame detail */}
          {frame && (
            <div className="flex-1 overflow-y-auto p-4 space-y-4 text-xs font-mono">
              {/* Meta */}
              <div className="flex gap-4 text-[10px] text-zinc-600">
                <span>
                  intent: <span className="text-amber-300">{frame.intent ?? "general"}</span>
                </span>
                <span>
                  model: <span className="text-amber-300">{frame.model_tier}</span>
                </span>
                <span>
                  msgs: <span className="text-amber-300">{frame.messages.length}</span>
                </span>
                <span className="ml-auto">
                  {new Date(frame.timestamp).toLocaleTimeString("it-IT")}
                </span>
              </div>

              {/* Messages */}
              <div className="space-y-2">
                <p className="text-[10px] font-sans font-semibold tracking-widest uppercase text-zinc-500">
                  Messages → LLM
                </p>
                {frame.messages.map((m, i) => {
                  const isOpen = expandedMsg === i;
                  const preview = m.content.slice(0, 120).replace(/\n/g, " ");
                  return (
                    <div
                      // biome-ignore lint/suspicious/noArrayIndexKey: debug panel messages have no stable id
                      key={`${m.role}-${i}`}
                      className="rounded-lg border border-zinc-800 bg-zinc-900 overflow-hidden"
                    >
                      <button
                        type="button"
                        onClick={() => setExpandedMsg(isOpen ? null : i)}
                        className="w-full flex items-start gap-2 px-3 py-2 text-left hover:bg-zinc-800/50 transition-colors"
                      >
                        <span
                          className={`flex-shrink-0 w-16 font-semibold ${ROLE_COLORS[m.role] ?? "text-zinc-400"}`}
                        >
                          {m.role}
                        </span>
                        <span className="text-zinc-500 truncate flex-1">
                          {isOpen ? "▲" : "▼"} {preview}
                          {m.content.length > 120 ? "…" : ""}
                        </span>
                      </button>
                      {isOpen && (
                        <div className="border-t border-zinc-800 px-3 py-2 max-h-64 overflow-y-auto">
                          <pre className="whitespace-pre-wrap text-zinc-300 leading-relaxed">
                            {m.content}
                          </pre>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {/* Injected sections */}
              {(frame.injected.memory_context ||
                frame.injected.tool_results ||
                frame.injected.connection_required) && (
                <div className="space-y-2">
                  <p className="text-[10px] font-sans font-semibold tracking-widest uppercase text-zinc-500">
                    Injected into system prompt
                  </p>

                  {frame.injected.memory_context && (
                    <div className="rounded-lg border border-emerald-900/50 bg-emerald-950/20 px-3 py-2">
                      <p className="text-emerald-500 text-[10px] font-sans font-semibold mb-1">
                        Memory context
                      </p>
                      <pre className="whitespace-pre-wrap text-emerald-300/80 leading-relaxed max-h-40 overflow-y-auto">
                        {frame.injected.memory_context}
                      </pre>
                    </div>
                  )}

                  {frame.injected.tool_results && (
                    <div className="rounded-lg border border-blue-900/50 bg-blue-950/20 px-3 py-2">
                      <p className="text-blue-400 text-[10px] font-sans font-semibold mb-1">
                        Tool results
                      </p>
                      <pre className="whitespace-pre-wrap text-blue-300/80 leading-relaxed max-h-40 overflow-y-auto">
                        {frame.injected.tool_results}
                      </pre>
                    </div>
                  )}

                  {frame.injected.connection_required && (
                    <div className="rounded-lg border border-amber-900/50 bg-amber-950/20 px-3 py-2">
                      <p className="text-amber-400 text-[10px] font-sans font-semibold mb-1">
                        Connection required
                      </p>
                      <pre className="whitespace-pre-wrap text-amber-300/80">
                        {JSON.stringify(frame.injected.connection_required, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* Footer */}
      <div className="border-t border-zinc-800 px-4 py-2 flex-shrink-0">
        <p className="text-[10px] text-zinc-600">
          Ctrl+Shift+D per chiudere · {frames.length} frame in memoria
        </p>
      </div>
    </div>
  );
}

// ── AgentThinkingBar ──────────────────────────────────────────────────────────

/** Human-readable labels for each tool the agent might call. */
const TOOL_LABELS: Record<string, string> = {
  email_read_inbox: "Lettura email",
  email_send: "Invio email",
  calendar_read: "Lettura calendario",
  calendar_create_event: "Creazione evento",
  slack_read_messages: "Lettura Slack",
  slack_send_message: "Invio messaggio Slack",
  http_request: "Richiesta HTTP",
  python_exec: "Esecuzione codice",
  skill_save: "Salvataggio skill",
  skill_list: "Elenco skill",
  connector_status: "Verifica connettori",
  memory_note: "Nota in memoria",
};

/**
 * Live tool-execution indicator shown while the agent is working.
 *
 * Renders a small pill below the last message for each tool that has been
 * invoked. Running tools show a spinner; completed tools show a checkmark.
 * The bar disappears automatically when the first response token arrives
 * (the hook clears agentActions on the first "token" event).
 */
function AgentThinkingBar({ actions }: { actions: AgentAction[] }) {
  if (actions.length === 0) return null;

  return (
    <div className="flex justify-start">
      <div className="rounded-2xl bg-zinc-800/60 border border-zinc-700/50 px-4 py-2.5 text-sm text-zinc-400 space-y-1.5 max-w-[80%]">
        {actions.map((action, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: agent actions have no stable id
          <div key={i} className="flex items-center gap-2">
            {action.status === "running" ? (
              <span
                role="status"
                className="inline-block h-3 w-3 rounded-full border-2 border-indigo-400 border-t-transparent animate-spin flex-shrink-0"
                aria-label="in esecuzione"
              />
            ) : action.status === "error" ? (
              <span className="text-red-400 flex-shrink-0">✕</span>
            ) : (
              <span className="text-emerald-400 flex-shrink-0">✓</span>
            )}
            <span className={action.status === "running" ? "text-zinc-300" : "text-zinc-500"}>
              {TOOL_LABELS[action.tool] ?? action.tool}
            </span>
            {action.preview && action.status === "done" && (
              <span className="text-zinc-600 truncate max-w-[200px]">— {action.preview}</span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

// useSearchParams() requires a Suspense boundary at build time
// (https://nextjs.org/docs/messages/missing-suspense-with-csr-bailout).
export default function ConversationPage() {
  return (
    <Suspense fallback={null}>
      <ConversationView />
    </Suspense>
  );
}

function ConversationView() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { data: session, isPending } = useSession();
  const [input, setInput] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);
  // Keep track of the last sent message text so we can auto-retry after connection
  const lastSentRef = useRef<string>("");
  // Track whether the ?q= param has been sent (send only once)
  const qSentRef = useRef(false);

  const sessionToken = session?.session?.token ?? "";
  const {
    messages,
    setMessages,
    status,
    isStreaming,
    historyLoading,
    send,
    debugFrames,
    clearDebugFrames,
    agentActions,
  } = useChat({
    conversationId: params.id,
    sessionToken,
    initialMessages: [],
  });

  // ── Proactive polling ─────────────────────────────────────────────────────
  // Poll GET /messages?after_id=... every 30s when tab is visible and not streaming.
  // This catches proactive messages stored by the background worker (separate process).
  const lastMessageIdRef = useRef<string | null>(null);
  useEffect(() => {
    // Update ref whenever messages change
    const lastMsg = messages[messages.length - 1];
    if (lastMsg && !lastMsg.pending && !lastMsg.streaming) {
      lastMessageIdRef.current = lastMsg.id;
    }
  }, [messages]);

  useEffect(() => {
    if (!sessionToken || !params.id) return;

    const poll = async () => {
      if (document.hidden) return; // skip when tab is not visible
      if (isStreaming) return; // skip during active response
      const afterId = lastMessageIdRef.current;
      if (!afterId) return;

      try {
        const res = await fetch(
          `${BACKEND_URL}/api/conversations/${params.id}/messages?after_id=${afterId}&limit=20`,
          { headers: { Authorization: `Bearer ${sessionToken}` } },
        );
        if (!res.ok) return;
        const data = (await res.json()) as {
          id: string;
          role: string;
          content: string;
          metadata?: { proactive?: boolean; source?: string } | null;
        }[];
        if (!data.length) return;

        const newMsgs = data
          .filter((m) => m.role === "user" || m.role === "assistant")
          .map((m) => ({
            id: String(m.id),
            role: m.role as "user" | "assistant",
            content: m.content,
            proactive: m.metadata?.proactive === true,
          }));

        if (newMsgs.length > 0) {
          setMessages((prev) => {
            const existingIds = new Set(prev.map((m) => m.id));
            const toAdd = newMsgs.filter((m) => !existingIds.has(m.id));
            return toAdd.length > 0 ? [...prev, ...toAdd] : prev;
          });
        }
      } catch {
        // ignore polling errors
      }
    };

    const interval = setInterval(() => {
      void poll();
    }, 30_000);

    return () => clearInterval(interval);
  }, [sessionToken, params.id, isStreaming, setMessages]);

  // ── Debug mode ────────────────────────────────────────────────────────────
  // Activated by: ?debug=1 in URL  OR  Ctrl+Shift+D keyboard shortcut
  const [debugOpen, setDebugOpen] = useState(() => {
    if (typeof window === "undefined") return false;
    const param = new URLSearchParams(window.location.search).get("debug");
    if (param === "1") {
      localStorage.setItem("caro_debug", "1");
      return true;
    }
    return localStorage.getItem("caro_debug") === "1";
  });

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.ctrlKey && e.shiftKey && e.key === "D") {
        e.preventDefault();
        setDebugOpen((v) => {
          const next = !v;
          localStorage.setItem("caro_debug", next ? "1" : "0");
          return next;
        });
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Scroll to bottom on new messages
  // biome-ignore lint/correctness/useExhaustiveDependencies: messages triggers the scroll
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  // Auto-send ?q= param once the WS is connected and history is loaded
  useEffect(() => {
    if (qSentRef.current) return;
    const q = searchParams.get("q");
    if (!q || status !== "connected" || historyLoading) return;
    qSentRef.current = true;
    lastSentRef.current = q;
    send(q);
    // Clean up URL without the q param
    window.history.replaceState({}, "", `/chat/${params.id}`);
  }, [status, historyLoading, searchParams, send, params.id]);

  // Redirect to login if unauthenticated
  useEffect(() => {
    if (!isPending && !session) {
      router.push("/login");
    }
  }, [isPending, session, router]);

  /** Called by ConnectionRequiredCard after the user successfully connects. */
  const handleConnected = useCallback(() => {
    const retry = lastSentRef.current;
    if (!retry || status !== "connected") return;
    // Small delay so the connector is visible to the backend before retrying
    setTimeout(() => {
      send(retry);
    }, 800);
  }, [send, status]);

  // ── Slash command handler ─────────────────────────────────────────────────

  const [cmdLoading, setCmdLoading] = useState(false);

  // ── Slash-command autocomplete menu ─────────────────────────────────────────
  const [cmdHighlight, setCmdHighlight] = useState(0);
  const [menuDismissed, setMenuDismissed] = useState(false);

  // Show the menu while the user is typing the command name (before any space).
  const slashMatches =
    input.startsWith("/") && !input.includes(" ")
      ? SLASH_COMMANDS.filter((c) => c.cmd.startsWith(input.toLowerCase()))
      : [];
  const showCmdMenu = slashMatches.length > 0 && !menuDismissed;

  async function selectCommand(cmd: string) {
    setMenuDismissed(true);
    setInput("");
    const handled = await handleSlashCommand(cmd);
    if (!handled && status === "connected") {
      lastSentRef.current = cmd;
      send(cmd);
    }
  }

  async function handleSlashCommand(cmd: string): Promise<boolean> {
    const lower = cmd.toLowerCase().trim();

    // Navigation commands — open another page of the app.
    const NAV: Record<string, string> = {
      "/vault": "/vault",
      "/documenti": "/documents",
      "/documents": "/documents",
      "/home": "/home",
    };
    if (lower in NAV) {
      router.push(NAV[lower]);
      return true;
    }

    // /clear — cancella i messaggi della chat corrente
    if (lower === "/clear") {
      setCmdLoading(true);
      try {
        const res = await fetch(`${BACKEND_URL}/api/conversations/${params.id}/messages`, {
          method: "DELETE",
          headers: { Authorization: `Bearer ${sessionToken}` },
        });
        if (!res.ok) throw new Error(await res.text());
        // Reload the page to force the chat hook to re-fetch an empty history
        window.location.reload();
      } catch {
        toast.error("Impossibile cancellare la chat.");
      } finally {
        setCmdLoading(false);
      }
      return true;
    }

    // /deletemem — cancella tutta la memoria dell'utente
    if (lower === "/deletemem") {
      setCmdLoading(true);
      try {
        const res = await fetch(`${BACKEND_URL}/api/memory/all`, {
          method: "DELETE",
          headers: { Authorization: `Bearer ${sessionToken}` },
        });
        if (!res.ok) throw new Error(await res.text());
        toast.success("Memoria cancellata. Caro non ricorda più nulla di te.");
      } catch {
        toast.error("Impossibile cancellare la memoria.");
      } finally {
        setCmdLoading(false);
      }
      return true;
    }

    // /restart — cancella la memoria E rifà l'onboarding
    if (lower === "/restart") {
      setCmdLoading(true);
      try {
        await fetch(`${BACKEND_URL}/api/memory/all`, {
          method: "DELETE",
          headers: { Authorization: `Bearer ${sessionToken}` },
        });
        toast.success("Memoria cancellata. Riavvio onboarding…");
        setTimeout(() => {
          window.location.href = "/onboarding";
        }, 1000);
      } catch {
        toast.error("Impossibile resettare. Riprova.");
        setCmdLoading(false);
      }
      return true;
    }

    return false; // not a known command
  }

  async function handleSend() {
    const trimmed = input.trim();
    if (!trimmed || isStreaming || cmdLoading) return;

    // Intercept slash commands before sending to the WebSocket
    if (trimmed.startsWith("/")) {
      setInput("");
      const handled = await handleSlashCommand(trimmed);
      if (handled) return;
      // Unknown command — let it through to the LLM as plain text
    }

    if (status !== "connected") return;
    lastSentRef.current = trimmed;
    send(trimmed);
    setInput("");
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    // When the command menu is open, arrows/enter/tab drive the menu.
    if (showCmdMenu) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setCmdHighlight((i) => (i + 1) % slashMatches.length);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setCmdHighlight((i) => (i - 1 + slashMatches.length) % slashMatches.length);
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        const pick = slashMatches[cmdHighlight] ?? slashMatches[0];
        void selectCommand(pick.cmd);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setMenuDismissed(true);
        return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    }
  }

  if (isPending) {
    return (
      <div className="flex h-screen items-center justify-center bg-zinc-950 text-zinc-400">
        Loading…
      </div>
    );
  }

  return (
    <div className="flex h-screen flex-col bg-zinc-950 text-zinc-50">
      {/* Debug panel (overlay) */}
      {debugOpen && (
        <DebugPanel
          frames={debugFrames}
          onClear={clearDebugFrames}
          onClose={() => {
            setDebugOpen(false);
            localStorage.setItem("caro_debug", "0");
          }}
        />
      )}

      {/* Topbar */}
      <div className="flex items-center gap-3 px-4 py-3 border-b border-zinc-800 bg-zinc-950">
        <button
          type="button"
          onClick={() => router.push("/home")}
          className="text-zinc-500 hover:text-zinc-200 transition-colors"
          aria-label="Torna alla home"
        >
          <svg
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            aria-hidden="true"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="M19 12H5M12 5l-7 7 7 7" />
          </svg>
        </button>
        <div className="flex items-center gap-2">
          <div className="h-6 w-6 rounded-md bg-indigo-500 flex items-center justify-center flex-shrink-0">
            <span className="text-[10px] font-bold text-white">C</span>
          </div>
          <span className="text-sm font-medium text-zinc-200">Caro</span>
        </div>
        <div className="ml-auto flex items-center gap-3">
          {/* Debug toggle button — always visible in topbar */}
          <button
            type="button"
            onClick={() =>
              setDebugOpen((v) => {
                const next = !v;
                localStorage.setItem("caro_debug", next ? "1" : "0");
                return next;
              })
            }
            className={`text-[10px] font-mono font-bold px-2 py-0.5 rounded transition-colors ${
              debugOpen
                ? "bg-amber-400/20 text-amber-400 border border-amber-400/40"
                : debugFrames.length > 0
                  ? "bg-zinc-800 text-amber-400 border border-zinc-700 hover:border-amber-400/40"
                  : "bg-zinc-900 text-zinc-600 border border-zinc-800 hover:text-zinc-400"
            }`}
            title="Ctrl+Shift+D"
          >
            {debugOpen
              ? "DEBUG ✕"
              : debugFrames.length > 0
                ? `DEBUG (${debugFrames.length})`
                : "DEBUG"}
          </button>
          <span
            className={`h-2 w-2 rounded-full inline-block ${status === "connected" ? "bg-emerald-400" : "bg-amber-400 animate-pulse"}`}
          />
        </div>
      </div>

      {/* Connection status bar */}
      {status !== "connected" && (
        <div className="bg-amber-900/40 px-4 py-1.5 text-center text-xs text-amber-300">
          {status === "connecting" && "Connecting…"}
          {status === "disconnected" && "Disconnected — reconnecting…"}
          {status === "error" && "Connection error — retrying…"}
        </div>
      )}

      {/* Messages area */}
      <div className="flex-1 overflow-y-auto px-4 py-6">
        <div className="mx-auto max-w-2xl space-y-4">
          {historyLoading && (
            <div className="space-y-4 py-2">
              {[80, 60, 90, 50].map((w) => (
                <div key={w} className="flex justify-start">
                  <div
                    className="h-10 animate-pulse rounded-2xl bg-zinc-800"
                    style={{ width: `${w}%` }}
                  />
                </div>
              ))}
            </div>
          )}
          {!historyLoading && messages.length === 0 && (
            <p className="text-center text-sm text-zinc-500">Inizia una conversazione con Caro.</p>
          )}
          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[80%] space-y-2 rounded-2xl px-4 py-2.5 text-sm ${
                  msg.role === "user"
                    ? "bg-indigo-600 text-white"
                    : msg.proactive
                      ? "bg-amber-950/60 border border-amber-800/40 text-zinc-100"
                      : "bg-zinc-800 text-zinc-100"
                } ${msg.pending ? "opacity-60" : ""}`}
              >
                {msg.role === "assistant" ? (
                  <>
                    {msg.proactive && (
                      <div className="flex items-center gap-1.5 mb-1">
                        <span className="text-[10px] font-semibold uppercase tracking-widest text-amber-400">
                          Caro
                        </span>
                        <span className="text-[10px] text-amber-600">proactive</span>
                      </div>
                    )}
                    <div className="prose prose-sm prose-invert max-w-none">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
                      {msg.streaming && (
                        <span className="ml-0.5 inline-block h-3.5 w-0.5 animate-pulse bg-zinc-400 align-middle" />
                      )}
                    </div>
                    {msg.connection_required && (
                      <ConnectionRequiredCard
                        cr={msg.connection_required}
                        token={sessionToken}
                        onConnected={handleConnected}
                      />
                    )}
                    {msg.pending_action && (
                      <PendingActionCard action={msg.pending_action} token={sessionToken} />
                    )}
                    {msg.document && <DocumentCard doc={msg.document} token={sessionToken} />}
                  </>
                ) : (
                  msg.content
                )}
              </div>
            </div>
          ))}
          {/* Live agent tool-execution bar — visible between messages and streaming response */}
          <AgentThinkingBar actions={agentActions} />
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Input area */}
      <div className="border-t border-zinc-800 px-4 py-4">
        <div className="relative mx-auto flex max-w-2xl items-end gap-3">
          {/* Slash-command autocomplete menu */}
          {showCmdMenu && (
            <div className="absolute bottom-full left-0 mb-2 w-full max-w-md overflow-hidden rounded-xl border border-zinc-700 bg-zinc-900 shadow-2xl">
              <p className="border-b border-zinc-800 px-3 py-1.5 text-[10px] font-semibold uppercase tracking-widest text-zinc-500">
                Comandi
              </p>
              {slashMatches.map((c, i) => (
                <button
                  key={c.cmd}
                  type="button"
                  onMouseEnter={() => setCmdHighlight(i)}
                  onClick={() => void selectCommand(c.cmd)}
                  className={`flex w-full items-center gap-3 px-3 py-2 text-left ${
                    i === cmdHighlight ? "bg-indigo-600/20" : "hover:bg-zinc-800/60"
                  }`}
                >
                  <span className="font-mono text-sm text-indigo-300">{c.cmd}</span>
                  <span className="truncate text-xs text-zinc-500">{c.desc}</span>
                </button>
              ))}
            </div>
          )}
          <textarea
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              setMenuDismissed(false);
              setCmdHighlight(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Scrivi un messaggio… · digita / per i comandi"
            rows={1}
            className="flex-1 resize-none rounded-xl border border-zinc-700 bg-zinc-900 px-4 py-3 text-sm text-zinc-50 placeholder-zinc-500 outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500"
            style={{ minHeight: "48px", maxHeight: "160px" }}
          />
          <button
            type="button"
            onClick={handleSend}
            disabled={
              !input.trim() ||
              (status !== "connected" && !input.trim().startsWith("/")) ||
              isStreaming ||
              cmdLoading
            }
            className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="Send message"
          >
            <svg
              xmlns="http://www.w3.org/2000/svg"
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <line x1="22" y1="2" x2="11" y2="13" />
              <polygon points="22 2 15 22 11 13 2 9 22 2" />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}
