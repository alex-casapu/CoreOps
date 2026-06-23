"use client";

/**
 * /home — Briefing Room.
 *
 * La schermata principale di Caro: non una chat vuota, ma un pannello
 * di controllo intelligente che mostra le priorità del giorno estratte
 * da email, calendario e memoria.
 *
 * Tab:
 *   Oggi     — briefing, priorità, calendario
 *   Azioni   — pending actions da approvare (con badge count)
 *   Memoria  — fatti che Caro ha imparato sull'utente
 *
 * L'input in basso porta alla conversazione principale (/chat/[mainId]).
 */

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useSession } from "@/lib/auth-client";

const B = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

/** Navigation slash commands available from the home input bar. */
const HOME_SLASH: { cmd: string; desc: string; path: string }[] = [
  { cmd: "/vault", desc: "Apri il Vault (Second Brain)", path: "/vault" },
  { cmd: "/documenti", desc: "Apri i tuoi documenti", path: "/documents" },
];

// ── Types ─────────────────────────────────────────────────────────────────────

interface PendingActionSummary {
  id: string;
  action_type: string;
  payload_preview: Record<string, string>;
  created_at: string;
}

// Full shape returned by GET /api/actions/pending
interface LivePendingAction {
  id: string;
  action_type: string;
  payload: Record<string, unknown>;
  risk_level: string;
  status: string;
  created_at: string;
}

interface CalendarEvent {
  id: string;
  title: string;
  start: string;
  end: string;
  attendees: string[];
  location: string;
}

interface Briefing {
  generated_at: string;
  greeting_name: string;
  pending_count: number;
  pending_actions: PendingActionSummary[];
  calendar_events: CalendarEvent[];
  profile_highlights: Record<string, unknown>;
  has_google_connected: boolean;
}

interface MemoryFact {
  key: string;
  value: unknown;
  updated_at: string;
}

type Tab = "oggi" | "azioni" | "memoria";

// ── Helpers ───────────────────────────────────────────────────────────────────

async function apiFetch<T>(path: string, token: string): Promise<T> {
  const r = await fetch(`${B}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json() as Promise<T>;
}

function fmtTime(iso: string) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" });
  } catch {
    return iso.slice(11, 16);
  }
}

function fmtDayLabel(iso: string) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    const today = new Date();
    const tomorrow = new Date(today);
    tomorrow.setDate(today.getDate() + 1);
    if (d.toDateString() === today.toDateString()) return "Oggi";
    if (d.toDateString() === tomorrow.toDateString()) return "Dom";
    return d.toLocaleDateString("it-IT", { weekday: "short", day: "numeric" });
  } catch {
    return "";
  }
}

function actionTypeLabel(type: string) {
  if (type.includes("send_email") || type.includes("compose")) return "📧 Email";
  if (type.includes("create_event") || type.includes("move_event")) return "📅 Evento";
  if (type.includes("slack") || type.includes("send_message")) return "💬 Slack";
  return "⚡ Azione";
}

function greetingByHour(name: string) {
  const h = new Date().getHours();
  if (h < 12) return `Buongiorno, ${name}.`;
  if (h < 18) return `Buon pomeriggio, ${name}.`;
  return `Buonasera, ${name}.`;
}

// ── Sub-components ────────────────────────────────────────────────────────────

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-[10px] font-semibold tracking-widest uppercase text-zinc-500 mb-2 px-0.5">
      {children}
    </p>
  );
}

function Card({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <div
      className={`rounded-xl border border-zinc-800 bg-zinc-900 divide-y divide-zinc-800 ${className}`}
    >
      {children}
    </div>
  );
}

function PriorityItem({
  urgency,
  title,
  meta,
  onAction,
  actionLabel = "Gestisci",
}: {
  urgency: "high" | "medium" | "low";
  title: string;
  meta?: string;
  onAction?: () => void;
  actionLabel?: string;
}) {
  const dotColor =
    urgency === "high" ? "bg-zinc-100" : urgency === "medium" ? "bg-amber-400" : "bg-zinc-600";
  return (
    <div className="flex items-start gap-3 px-4 py-3">
      <span className={`mt-1.5 h-2 w-2 rounded-full flex-shrink-0 ${dotColor}`} />
      <div className="flex-1 min-w-0">
        <p className="text-sm text-zinc-200 leading-snug">{title}</p>
        {meta && <p className="text-xs text-zinc-500 mt-0.5">{meta}</p>}
      </div>
      {onAction && (
        <button
          type="button"
          onClick={onAction}
          className="flex-shrink-0 text-xs text-zinc-400 hover:text-zinc-100 bg-zinc-800 hover:bg-zinc-700 rounded-md px-2.5 py-1 transition-colors"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}

function CalendarRow({ event }: { event: CalendarEvent }) {
  const timeLabel = fmtDayLabel(event.start);
  const timeStr = fmtTime(event.start);
  return (
    <div className="flex items-start gap-3 px-4 py-3">
      <div className="flex flex-col items-end min-w-[48px]">
        <span className="text-[10px] text-zinc-500">{timeLabel}</span>
        <span className="text-xs font-mono text-zinc-400">{timeStr}</span>
      </div>
      <div className="w-0.5 self-stretch bg-zinc-700 rounded mx-1 flex-shrink-0" />
      <div className="flex-1 min-w-0">
        <p className="text-sm text-zinc-200 truncate">{event.title}</p>
        <p className="text-xs text-zinc-500 mt-0.5">
          {event.attendees.length > 0 && `${event.attendees.length} partecipanti`}
          {event.location ? ` · ${event.location}` : ""}
        </p>
      </div>
    </div>
  );
}

function ActionCard({
  action,
  token,
  onDone,
}: {
  action: LivePendingAction;
  token: string;
  onDone: () => void;
}) {
  const [loading, setLoading] = useState(false);

  async function approve() {
    setLoading(true);
    try {
      const r = await fetch(`${B}/api/actions/${action.id}/approve`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      });
      if (!r.ok) throw new Error();
      toast.success("Azione approvata ed eseguita");
      onDone();
    } catch {
      toast.error("Errore nell'approvazione");
    } finally {
      setLoading(false);
    }
  }

  async function reject() {
    setLoading(true);
    try {
      const r = await fetch(`${B}/api/actions/${action.id}/reject`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "Rifiutato dall'utente" }),
      });
      if (!r.ok) throw new Error();
      toast.success("Azione rifiutata");
      onDone();
    } catch {
      toast.error("Errore nel rifiuto");
    } finally {
      setLoading(false);
    }
  }

  // Show the most relevant fields from the full payload
  const PREVIEW_KEYS = ["to", "subject", "body", "title", "channel", "text", "start", "end"];
  const previewEntries = PREVIEW_KEYS.flatMap((k) =>
    action.payload[k] !== undefined && action.payload[k] !== ""
      ? [[k, String(action.payload[k])] as [string, string]]
      : [],
  );
  const label = actionTypeLabel(action.action_type);

  return (
    <div className="px-4 py-4 flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-zinc-400">{label}</span>
        <span className="text-xs text-zinc-600">
          {new Date(action.created_at).toLocaleTimeString("it-IT", {
            hour: "2-digit",
            minute: "2-digit",
          })}
        </span>
      </div>
      {previewEntries.map(([k, v]) => (
        <div key={k} className="flex gap-2 text-xs">
          <span className="text-zinc-500 capitalize min-w-[52px]">{k}:</span>
          <span
            className={`text-zinc-300 ${k === "body" || k === "text" ? "whitespace-pre-wrap" : "truncate"}`}
          >
            {k === "body" || k === "text" ? v.slice(0, 300) + (v.length > 300 ? "…" : "") : v}
          </span>
        </div>
      ))}
      <div className="flex gap-2 pt-1">
        <button
          type="button"
          onClick={approve}
          disabled={loading}
          className="flex-1 rounded-lg bg-zinc-100 text-zinc-900 text-xs font-semibold py-2 hover:bg-white transition-colors disabled:opacity-50"
        >
          {loading ? "…" : "✓ Approva"}
        </button>
        <button
          type="button"
          onClick={reject}
          disabled={loading}
          className="rounded-lg border border-zinc-700 text-zinc-400 text-xs font-medium px-3 py-2 hover:text-zinc-100 hover:border-zinc-500 transition-colors disabled:opacity-50"
        >
          Rifiuta
        </button>
      </div>
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────────

export default function HomePage() {
  const { data: session, isPending } = useSession();
  const router = useRouter();
  const token = session?.session?.token ?? "";

  const [tab, setTab] = useState<Tab>("oggi");
  const [briefing, setBriefing] = useState<Briefing | null>(null);
  const [briefingLoading, setBriefingLoading] = useState(true);
  const [mainConvId, setMainConvId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [memory, setMemory] = useState<MemoryFact[]>([]);
  const [memoryLoading, setMemoryLoading] = useState(false);
  // Live pending actions — fetched fresh every time the "azioni" tab is opened
  const [liveActions, setLiveActions] = useState<LivePendingAction[] | null>(null);
  const [actionsLoading, setActionsLoading] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const today = new Date().toLocaleDateString("it-IT", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });

  // ── redirect if not logged in ───────────────────────────────────────────────
  useEffect(() => {
    if (!isPending && !session) router.push("/login?next=/home");
  }, [isPending, session, router]);

  // ── fetch briefing + main conversation id ──────────────────────────────────
  useEffect(() => {
    if (!token) return;

    Promise.all([
      apiFetch<Briefing>("/api/briefing/today", token),
      apiFetch<{ id: string }>("/api/conversations/main", token),
    ])
      .then(([b, conv]) => {
        // New-user detection: if no profile facts yet → go through onboarding
        if (Object.keys(b.profile_highlights).length === 0) {
          router.replace("/onboarding");
          return;
        }
        setBriefing(b);
        setMainConvId(conv.id);
      })
      .catch(() => toast.error("Errore nel caricamento del briefing"))
      .finally(() => setBriefingLoading(false));
  }, [token, router.replace]);

  // ── fetch pending actions every time tab=azioni is opened ────────────────
  useEffect(() => {
    if (tab !== "azioni" || !token) return;
    setActionsLoading(true);
    // Fetch full pending list directly — not from stale briefing snapshot
    fetch(`${B}/api/actions/pending`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => (r.ok ? r.json() : []))
      .then((data: LivePendingAction[]) => setLiveActions(Array.isArray(data) ? data : []))
      .catch(() => setLiveActions([]))
      .finally(() => setActionsLoading(false));
  }, [tab, token]);

  // ── fetch memory when tab=memoria ─────────────────────────────────────────
  useEffect(() => {
    if (tab !== "memoria" || !token || memory.length > 0) return;
    setMemoryLoading(true);
    apiFetch<MemoryFact[]>("/api/memory/profile", token)
      .then((data) => {
        // API returns list[ProfileEntryOut] — each item has {key, value, updated_at}
        setMemory(Array.isArray(data) ? data : []);
      })
      .catch(() => {})
      .finally(() => setMemoryLoading(false));
  }, [tab, token, memory.length]);

  // ── slash-command menu (navigation) ───────────────────────────────────────
  const [cmdHighlight, setCmdHighlight] = useState(0);
  const [menuDismissed, setMenuDismissed] = useState(false);
  const slashMatches =
    input.startsWith("/") && !input.includes(" ")
      ? HOME_SLASH.filter((c) => c.cmd.startsWith(input.toLowerCase()))
      : [];
  const showCmdMenu = slashMatches.length > 0 && !menuDismissed;

  function selectCommand(path: string) {
    setMenuDismissed(true);
    setInput("");
    router.push(path);
  }

  // ── send message → go to conversation ─────────────────────────────────────
  function handleSend() {
    const text = input.trim();
    if (!text || !mainConvId) return;
    // Navigate to chat with pre-filled message via URL param
    router.push(`/chat/${mainConvId}?q=${encodeURIComponent(text)}`);
  }

  function handleKeyDown(e: React.KeyboardEvent) {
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
        selectCommand((slashMatches[cmdHighlight] ?? slashMatches[0]).path);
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
      handleSend();
    }
  }

  // ── tap priority item → go to conversation with context ───────────────────
  function goToChat(context?: string) {
    if (!mainConvId) return;
    const url = context
      ? `/chat/${mainConvId}?q=${encodeURIComponent(context)}`
      : `/chat/${mainConvId}`;
    router.push(url);
  }

  // "Oggi" tab preview uses briefing snapshot (ok — it's just a preview)
  const briefingActions = briefing?.pending_actions ?? [];
  // Badge count: prefer live data if we've fetched it, otherwise briefing count
  const pendingCount =
    liveActions !== null ? liveActions.length : briefing ? briefing.pending_count : 0;

  // ── skeleton ───────────────────────────────────────────────────────────────
  if (isPending || (briefingLoading && !briefing)) {
    return (
      <div className="flex min-h-screen flex-col bg-zinc-950">
        <div className="flex-1 p-6 space-y-4 max-w-xl mx-auto w-full">
          {[100, 60, 80].map((w) => (
            <div
              key={w}
              className="h-4 animate-pulse rounded bg-zinc-800"
              style={{ width: `${w}%` }}
            />
          ))}
          <div className="h-32 animate-pulse rounded-xl bg-zinc-900 mt-6" />
          <div className="h-24 animate-pulse rounded-xl bg-zinc-900" />
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-zinc-950 text-zinc-50">
      {/* ── Topbar ── */}
      <header className="flex items-center justify-between px-5 py-3 border-b border-zinc-800 bg-zinc-950/80 backdrop-blur sticky top-0 z-10">
        <div className="flex items-center gap-2.5">
          <div className="h-7 w-7 rounded-lg bg-indigo-500 flex items-center justify-center flex-shrink-0">
            <span className="text-xs font-bold text-white">C</span>
          </div>
          <span className="font-semibold text-sm">Caro</span>
        </div>
        <button
          type="button"
          onClick={() => router.push("/settings/connectors")}
          title="Impostazioni e integrazioni"
          className="h-7 w-7 rounded-full bg-zinc-800 border border-zinc-700 flex items-center justify-center text-xs font-semibold text-zinc-400 hover:text-zinc-100 transition-colors"
        >
          {briefing?.greeting_name?.[0]?.toUpperCase() ?? "A"}
        </button>
      </header>

      {/* ── Tab bar ── */}
      <div className="flex border-b border-zinc-800 bg-zinc-950">
        {(["oggi", "azioni", "memoria"] as Tab[]).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            className={`flex-1 py-2.5 text-xs font-medium transition-colors relative capitalize ${
              tab === t ? "text-zinc-50" : "text-zinc-500 hover:text-zinc-300"
            }`}
          >
            {t === "azioni" && pendingCount > 0 ? (
              <span className="flex items-center justify-center gap-1.5">
                Azioni
                <span className="bg-indigo-500 text-white text-[9px] font-bold rounded-full px-1.5 py-0.5 leading-none">
                  {pendingCount}
                </span>
              </span>
            ) : (
              t.charAt(0).toUpperCase() + t.slice(1)
            )}
            {tab === t && (
              <span className="absolute bottom-0 left-4 right-4 h-0.5 bg-indigo-500 rounded-t" />
            )}
          </button>
        ))}
      </div>

      {/* ── Content ── */}
      <main className="flex-1 overflow-y-auto pb-28">
        <div className="max-w-xl mx-auto px-4 py-5 space-y-5">
          {/* ═══ TAB: OGGI ═══ */}
          {tab === "oggi" && briefing && (
            <>
              {/* Date + greeting */}
              <div>
                <p className="text-xs text-zinc-500 capitalize">{today}</p>
                <h1 className="text-xl font-bold mt-0.5">
                  {greetingByHour(briefing.greeting_name)}
                </h1>
                {pendingCount > 0 && (
                  <p className="text-sm text-zinc-400 mt-1">
                    {pendingCount === 1
                      ? "1 azione richiede la tua approvazione."
                      : `${pendingCount} azioni richiedono la tua approvazione.`}
                  </p>
                )}
              </div>

              {/* Pending actions preview (top 2) — uses briefing snapshot as hint */}
              {briefingActions.length > 0 && (
                <div>
                  <SectionLabel>In attesa di approvazione</SectionLabel>
                  <Card>
                    {briefingActions.slice(0, 2).map((a) => (
                      <div key={a.id}>
                        <PriorityItem
                          urgency="high"
                          title={`${actionTypeLabel(a.action_type)} — ${
                            a.payload_preview.subject ??
                            a.payload_preview.title ??
                            a.payload_preview.channel ??
                            "Azione pendente"
                          }`}
                          meta={`A: ${a.payload_preview.to ?? a.payload_preview.channel ?? "—"}`}
                          onAction={() => setTab("azioni")}
                          actionLabel="Rivedi"
                        />
                      </div>
                    ))}
                    {pendingCount > 2 && (
                      <button
                        type="button"
                        onClick={() => setTab("azioni")}
                        className="w-full px-4 py-2.5 text-xs text-zinc-500 hover:text-zinc-300 transition-colors"
                      >
                        Vedi tutte le {pendingCount} azioni →
                      </button>
                    )}
                  </Card>
                </div>
              )}

              {/* Calendar events */}
              {briefing.calendar_events.length > 0 && (
                <div>
                  <SectionLabel>Prossime 48 ore</SectionLabel>
                  <Card>
                    {briefing.calendar_events.slice(0, 5).map((ev) => (
                      <CalendarRow key={ev.id} event={ev} />
                    ))}
                  </Card>
                </div>
              )}

              {/* No Google connected → nudge */}
              {!briefing.has_google_connected && (
                <div>
                  <SectionLabel>Connetti i tuoi account</SectionLabel>
                  <Card>
                    <PriorityItem
                      urgency="medium"
                      title="Collega Google per vedere email e calendario"
                      meta="Caro può fare molto di più con accesso a Gmail e Calendar"
                      onAction={() => goToChat("Collega il mio account Google")}
                      actionLabel="Collega"
                    />
                  </Card>
                </div>
              )}

              {/* Empty state */}
              {pendingCount === 0 &&
                briefing.calendar_events.length === 0 &&
                briefing.has_google_connected && (
                  <div className="text-center py-12">
                    <p className="text-4xl mb-3">✓</p>
                    <p className="text-sm font-medium text-zinc-300">Tutto in ordine.</p>
                    <p className="text-xs text-zinc-500 mt-1">
                      Nessuna azione in attesa, nessun evento imminente.
                    </p>
                  </div>
                )}

              {/* Quick actions */}
              <div>
                <SectionLabel>Cosa vuoi fare?</SectionLabel>
                <div className="grid grid-cols-2 gap-2">
                  {[
                    {
                      label: "📧 Mostra email importanti",
                      q: "Mostrami le email più importanti di oggi",
                    },
                    { label: "📅 Cosa ho oggi?", q: "Cosa ho in calendario oggi?" },
                    { label: "✍️ Scrivi una mail", q: "Aiutami a scrivere una email" },
                    { label: "💬 Manda un messaggio", q: "Manda un messaggio su Slack" },
                  ].map((item) => (
                    <button
                      key={item.q}
                      type="button"
                      onClick={() => goToChat(item.q)}
                      className="rounded-xl border border-zinc-800 bg-zinc-900 px-3 py-3 text-left text-xs text-zinc-400 hover:border-zinc-600 hover:text-zinc-200 transition-colors"
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}

          {/* ═══ TAB: AZIONI ═══ */}
          {tab === "azioni" && (
            <>
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-lg font-bold">Azioni in attesa</h2>
                  <p className="text-sm text-zinc-500 mt-0.5">
                    Rivedi e approva le azioni proposte dall'assistente.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setLiveActions(null);
                    setTab("oggi");
                    setTimeout(() => setTab("azioni"), 0);
                  }}
                  className="text-xs text-zinc-500 hover:text-zinc-300 transition-colors"
                  title="Aggiorna"
                >
                  ↻
                </button>
              </div>

              {actionsLoading ? (
                <div className="space-y-3">
                  {[1, 2].map((i) => (
                    <div key={i} className="h-28 animate-pulse rounded-xl bg-zinc-900" />
                  ))}
                </div>
              ) : (liveActions ?? []).length === 0 ? (
                <div className="text-center py-16">
                  <p className="text-4xl mb-3">✓</p>
                  <p className="text-sm font-medium text-zinc-300">Nessuna azione in attesa.</p>
                  <p className="text-xs text-zinc-500 mt-1">
                    Le azioni proposte dall'assistente appariranno qui.
                  </p>
                </div>
              ) : (
                <div className="space-y-3">
                  {(liveActions ?? []).map((a) => (
                    <Card key={a.id}>
                      <ActionCard
                        action={a}
                        token={token}
                        onDone={() =>
                          setLiveActions((prev) =>
                            prev ? prev.filter((x) => x.id !== a.id) : prev,
                          )
                        }
                      />
                    </Card>
                  ))}
                </div>
              )}
            </>
          )}

          {/* ═══ TAB: MEMORIA ═══ */}
          {tab === "memoria" && (
            <>
              <div>
                <h2 className="text-lg font-bold">Cosa so di te</h2>
                <p className="text-sm text-zinc-500 mt-0.5">
                  Fatti che Caro ha imparato. Puoi correggerli parlando con me.
                </p>
              </div>

              {memoryLoading ? (
                <div className="space-y-2">
                  {[1, 2, 3].map((i) => (
                    <div key={i} className="h-12 animate-pulse rounded-xl bg-zinc-900" />
                  ))}
                </div>
              ) : memory.length === 0 ? (
                <div className="text-center py-16">
                  <p className="text-4xl mb-3">🧠</p>
                  <p className="text-sm font-medium text-zinc-300">
                    Nessun fatto memorizzato ancora.
                  </p>
                  <p className="text-xs text-zinc-500 mt-1">
                    Man mano che usi Caro, imparerò le tue preferenze.
                  </p>
                </div>
              ) : (
                <Card>
                  {memory.map((fact) => (
                    <div key={fact.key} className="px-4 py-3 flex items-start gap-3">
                      <div className="flex-1 min-w-0">
                        <p className="text-xs text-zinc-500 capitalize">
                          {fact.key.replace(/_/g, " ")}
                        </p>
                        <p className="text-sm text-zinc-200 mt-0.5 truncate">
                          {Array.isArray(fact.value)
                            ? (fact.value as string[]).join(", ")
                            : String(fact.value)}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => goToChat(`Correggi il fatto "${fact.key}": ${fact.value}`)}
                        className="text-xs text-zinc-600 hover:text-zinc-400 transition-colors flex-shrink-0"
                      >
                        Correggi
                      </button>
                    </div>
                  ))}
                </Card>
              )}

              <button
                type="button"
                onClick={() => goToChat("Aggiorna le mie informazioni nel profilo")}
                className="w-full rounded-xl border border-zinc-800 py-3 text-sm text-zinc-500 hover:text-zinc-300 hover:border-zinc-600 transition-colors"
              >
                + Aggiorna il mio profilo
              </button>
            </>
          )}
        </div>
      </main>

      {/* ── Persistent input bar ── */}
      <div className="fixed bottom-0 left-0 right-0 border-t border-zinc-800 bg-zinc-950/95 backdrop-blur px-4 py-3 z-20">
        <div className="relative max-w-xl mx-auto flex items-end gap-2">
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
                  onClick={() => selectCommand(c.path)}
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
            ref={inputRef}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              setMenuDismissed(false);
              setCmdHighlight(0);
            }}
            onKeyDown={handleKeyDown}
            placeholder="Chiedimi qualcosa… · digita / per i comandi"
            rows={1}
            className="flex-1 resize-none rounded-2xl border border-zinc-700 bg-zinc-900 px-4 py-3 text-sm text-zinc-50 placeholder-zinc-600 outline-none focus:border-indigo-500 transition-colors"
            style={{ maxHeight: 120 }}
          />
          <button
            type="button"
            onClick={handleSend}
            disabled={!input.trim() || !mainConvId}
            className="h-10 w-10 rounded-full bg-indigo-500 flex items-center justify-center flex-shrink-0 hover:bg-indigo-400 disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
            aria-label="Invia"
          >
            <svg
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="white"
              strokeWidth="2.5"
              strokeLinecap="round"
              aria-hidden="true"
              strokeLinejoin="round"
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
