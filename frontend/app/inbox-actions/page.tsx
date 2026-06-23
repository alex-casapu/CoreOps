"use client";

/**
 * Inbox Actions page — pending actions awaiting user approval.
 *
 * Shows cards for each pending action with:
 *   - type, destination, subject, draft body
 *   - assumptions and provenance (collapsible)
 *   - Approve / Edit / Reject buttons
 *   - Bulk approve (checkbox + "Approva selezionate")
 */

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useSession } from "@/lib/auth-client";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

// ── Types ─────────────────────────────────────────────────────────────────────

type PendingAction = {
  id: string;
  action_type: string;
  payload: Record<string, unknown>;
  assumptions: Record<string, unknown>;
  provenance: Record<string, unknown>;
  risk_level: string;
  status: string;
  conversation_id: string | null;
  created_at: string;
  updated_at: string;
};

// ── Helpers ───────────────────────────────────────────────────────────────────

function actionLabel(type: string): string {
  const map: Record<string, string> = {
    "gmail.send_email": "📧 Invia email",
    "gmail.compose_draft": "📝 Salva bozza",
    "gcal.create_event": "📅 Crea evento",
  };
  return map[type] ?? type;
}

function riskBadge(level: string) {
  const styles: Record<string, string> = {
    read_only: "bg-zinc-800 text-zinc-400",
    write_internal: "bg-blue-900/40 text-blue-300",
    write_external: "bg-amber-900/40 text-amber-300",
  };
  return (
    <span
      className={`rounded px-2 py-0.5 text-xs font-medium ${styles[level] ?? "bg-zinc-800 text-zinc-400"}`}
    >
      {level.replace("_", " ")}
    </span>
  );
}

// ── ActionCard ────────────────────────────────────────────────────────────────

function ActionCard({
  action,
  selected,
  onSelect,
  onDone,
  token,
}: {
  action: PendingAction;
  selected: boolean;
  onSelect: (id: string, checked: boolean) => void;
  onDone: (id: string) => void;
  token: string;
}) {
  const [editing, setEditing] = useState(false);
  const [editedPayload, setEditedPayload] = useState(JSON.stringify(action.payload, null, 2));
  const [showMeta, setShowMeta] = useState(false);
  const [loading, setLoading] = useState(false);

  const headers = { "Content-Type": "application/json", Authorization: `Bearer ${token}` };

  async function approve() {
    setLoading(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/actions/${action.id}/approve`, {
        method: "POST",
        headers,
      });
      if (!res.ok) throw new Error(await res.text());
      toast.success("Azione approvata ed eseguita");
      onDone(action.id);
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
      const res = await fetch(`${BACKEND_URL}/api/actions/${action.id}/edit-and-approve`, {
        method: "POST",
        headers,
        body: JSON.stringify({ payload: parsed }),
      });
      if (!res.ok) throw new Error(await res.text());
      toast.success("Azione modificata e approvata");
      onDone(action.id);
    } catch {
      toast.error("Errore nel salvataggio");
    } finally {
      setLoading(false);
    }
  }

  async function reject() {
    setLoading(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/actions/${action.id}/reject`, {
        method: "POST",
        headers,
        body: JSON.stringify({ reason: "Rifiutato dall'utente" }),
      });
      if (!res.ok) throw new Error(await res.text());
      toast.success("Azione rifiutata");
      onDone(action.id);
    } catch {
      toast.error("Errore nel rifiuto");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div
      className={`rounded-xl border p-5 space-y-3 transition-colors ${selected ? "border-indigo-500 bg-indigo-950/20" : "border-zinc-800 bg-zinc-900"}`}
    >
      {/* Header */}
      <div className="flex items-start gap-3">
        <input
          type="checkbox"
          checked={selected}
          onChange={(e) => onSelect(action.id, e.target.checked)}
          className="mt-1 h-4 w-4 rounded border-zinc-600 bg-zinc-800 accent-indigo-500"
        />
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-semibold text-zinc-100">{actionLabel(action.action_type)}</span>
            {riskBadge(action.risk_level)}
          </div>
          {!!action.payload.to && (
            <p className="text-sm text-zinc-400 mt-0.5">
              A: <span className="text-zinc-200">{String(action.payload.to)}</span>
            </p>
          )}
          {!!action.payload.subject && (
            <p className="text-sm text-zinc-400">
              Oggetto: <span className="text-zinc-200">{String(action.payload.subject)}</span>
            </p>
          )}
        </div>
        <span className="text-xs text-zinc-600 shrink-0">
          {new Date(action.created_at).toLocaleTimeString("it-IT", {
            hour: "2-digit",
            minute: "2-digit",
          })}
        </span>
      </div>

      {/* Body / draft */}
      {!!action.payload.body && !editing && (
        <pre className="rounded-lg bg-zinc-950 border border-zinc-800 px-4 py-3 text-sm text-zinc-300 whitespace-pre-wrap font-sans">
          {String(action.payload.body)}
        </pre>
      )}

      {/* Edit mode */}
      {editing && (
        <textarea
          value={editedPayload}
          onChange={(e) => setEditedPayload(e.target.value)}
          rows={10}
          className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-300 font-mono outline-none focus:border-indigo-500"
        />
      )}

      {/* Metadata toggle */}
      <button
        type="button"
        onClick={() => setShowMeta((v) => !v)}
        className="text-xs text-zinc-500 hover:text-zinc-300"
      >
        {showMeta ? "▲ Nascondi dettagli" : "▼ Mostra assunzioni e provenienza"}
      </button>

      {showMeta && (
        <div className="space-y-2 text-xs">
          {Object.keys(action.assumptions).length > 0 && (
            <div>
              <p className="text-zinc-500 font-medium mb-1">Assunzioni</p>
              <pre className="rounded bg-zinc-950 px-3 py-2 text-zinc-400">
                {JSON.stringify(action.assumptions, null, 2)}
              </pre>
            </div>
          )}
          {Object.keys(action.provenance).length > 0 && (
            <div>
              <p className="text-zinc-500 font-medium mb-1">Provenienza</p>
              <pre className="rounded bg-zinc-950 px-3 py-2 text-zinc-400">
                {JSON.stringify(action.provenance, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}

      {/* Action buttons */}
      <div className="flex gap-2 flex-wrap pt-1">
        {!editing ? (
          <>
            <button
              type="button"
              onClick={approve}
              disabled={loading}
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {loading ? "…" : "✓ Approva"}
            </button>
            <button
              type="button"
              onClick={() => setEditing(true)}
              disabled={loading}
              className="rounded-lg border border-zinc-700 px-4 py-1.5 text-sm font-medium text-zinc-300 hover:border-zinc-500"
            >
              ✎ Modifica
            </button>
            <button
              type="button"
              onClick={reject}
              disabled={loading}
              className="rounded-lg px-4 py-1.5 text-sm font-medium text-red-400 hover:text-red-300"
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
              className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {loading ? "…" : "✓ Salva e approva"}
            </button>
            <button
              type="button"
              onClick={() => {
                setEditing(false);
                setEditedPayload(JSON.stringify(action.payload, null, 2));
              }}
              className="rounded-lg px-4 py-1.5 text-sm font-medium text-zinc-400 hover:text-zinc-200"
            >
              Annulla
            </button>
          </>
        )}
      </div>
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function InboxActionsPage() {
  const router = useRouter();
  const { data: session, isPending } = useSession();
  const [actions, setActions] = useState<PendingAction[]>([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkLoading, setBulkLoading] = useState(false);

  const token = session?.session?.token ?? "";

  useEffect(() => {
    if (!isPending && !session) router.push("/login");
  }, [isPending, session, router]);

  useEffect(() => {
    if (!token) return;
    fetch(`${BACKEND_URL}/api/actions/pending`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : []))
      .then((data: PendingAction[]) => setActions(data))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [token]);

  function handleSelect(id: string, checked: boolean) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function handleDone(id: string) {
    setActions((prev) => prev.filter((a) => a.id !== id));
    setSelected((prev) => {
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
  }

  async function bulkApprove() {
    setBulkLoading(true);
    // Sequential (not parallel) to respect Gmail rate limits
    for (const id of selected) {
      try {
        const res = await fetch(`${BACKEND_URL}/api/actions/${id}/approve`, {
          method: "POST",
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) handleDone(id);
        else toast.error(`Errore su azione ${id.slice(0, 8)}…`);
      } catch {
        toast.error(`Errore di rete su ${id.slice(0, 8)}…`);
      }
    }
    setSelected(new Set());
    setBulkLoading(false);
    toast.success("Approvazione bulk completata");
  }

  if (isPending || loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-zinc-950 text-zinc-400">
        Caricamento…
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-zinc-950 px-4 py-10 text-zinc-50">
      <div className="mx-auto max-w-2xl space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between">
          <div>
            <h1 className="text-2xl font-bold">Azioni in attesa</h1>
            <p className="mt-1 text-sm text-zinc-400">
              Approva, modifica o rifiuta le azioni proposte da Caro.
            </p>
          </div>
          {selected.size > 0 && (
            <button
              type="button"
              onClick={bulkApprove}
              disabled={bulkLoading}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {bulkLoading ? "Approvando…" : `✓ Approva selezionate (${selected.size})`}
            </button>
          )}
        </div>

        {/* Actions list */}
        {actions.length === 0 ? (
          <div className="rounded-xl border border-zinc-800 px-6 py-12 text-center">
            <p className="text-zinc-500">Nessuna azione in attesa.</p>
            <p className="mt-1 text-sm text-zinc-600">
              Le azioni proposte da Caro appariranno qui prima di essere eseguite.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {actions.map((action) => (
              <ActionCard
                key={action.id}
                action={action}
                selected={selected.has(action.id)}
                onSelect={handleSelect}
                onDone={handleDone}
                token={token}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
