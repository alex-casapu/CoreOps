"use client";

/**
 * Memory Review page — shows what Caro remembers about the user.
 *
 * Tabs:
 *   1. Profilo      — key/value pairs extracted from conversations
 *   2. Fatti        — entity facts with source references
 *   3. Preferenze   — structured preferences with stability scores
 */

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useSession } from "@/lib/auth-client";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

// ── Types ─────────────────────────────────────────────────────────────────────

type ProfileEntry = {
  key: string;
  value: unknown;
  confidence_signal: Record<string, unknown>;
  updated_at: string;
};

type Fact = {
  id: string;
  entity_id: string;
  fact_key: string;
  fact_value: unknown;
  source_refs: Array<Record<string, unknown>>;
  valid_from: string;
};

type Preference = {
  id: string;
  pref_class: string;
  pref_key: string;
  pref_value: unknown;
  stability_score: number;
  effective_stability: number;
  source_type: string;
  evidence_count: number;
  last_confirmed_at: string;
  pinned: boolean;
  forgotten: boolean;
  updated_at: string;
};

type Tab = "profile" | "facts" | "preferences";

// ── Helpers ───────────────────────────────────────────────────────────────────

function formatValue(v: unknown): string {
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  return JSON.stringify(v);
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("it-IT", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

const SOURCE_LABELS: Record<string, string> = {
  explicit: "Esplicito",
  structural: "Strutturale",
  behavioral: "Comportamentale",
  inferred: "Inferito",
};

const CLASS_COLORS: Record<string, string> = {
  style: "bg-violet-900/40 text-violet-300",
  identity: "bg-sky-900/40 text-sky-300",
  tooling: "bg-emerald-900/40 text-emerald-300",
  veto: "bg-red-900/40 text-red-300",
  goal: "bg-amber-900/40 text-amber-300",
  channel: "bg-pink-900/40 text-pink-300",
};

// ── Components ────────────────────────────────────────────────────────────────

function ProfileSection({ profile }: { profile: ProfileEntry[] }) {
  if (profile.length === 0) {
    return (
      <p className="text-sm text-zinc-500">
        Nessun dato di profilo ancora. Inizia una conversazione!
      </p>
    );
  }
  return (
    <div className="divide-y divide-zinc-800 rounded-xl border border-zinc-800">
      {profile.map((entry) => (
        <div key={entry.key} className="flex items-start justify-between gap-4 px-4 py-3">
          <div className="min-w-0 flex-1">
            <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">{entry.key}</p>
            <p className="mt-0.5 break-words text-sm text-zinc-100">{formatValue(entry.value)}</p>
          </div>
          <span className="shrink-0 text-xs text-zinc-600">{formatDate(entry.updated_at)}</span>
        </div>
      ))}
    </div>
  );
}

function FactRow({
  fact,
  token,
  onCorrected,
}: {
  fact: Fact;
  token: string;
  onCorrected: (newFact: Fact) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [newValue, setNewValue] = useState(formatValue(fact.fact_value));
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);

  async function handleSave() {
    setSaving(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/memory/facts/${fact.id}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ new_value: newValue, reason }),
      });
      if (!res.ok) throw new Error(await res.text());
      const updated: Fact = await res.json();
      onCorrected(updated);
      setEditing(false);
      toast.success("Fatto corretto");
    } catch {
      toast.error("Errore nel salvataggio");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="px-4 py-3">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">
            {fact.fact_key}
          </p>
          {editing ? (
            <div className="mt-2 space-y-2">
              <input
                type="text"
                value={newValue}
                onChange={(e) => setNewValue(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-sm text-zinc-50 outline-none focus:border-indigo-500"
              />
              <input
                type="text"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Motivo della correzione (opzionale)"
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-sm text-zinc-400 outline-none focus:border-indigo-500"
              />
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={handleSave}
                  disabled={saving}
                  className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {saving ? "Salvo…" : "Salva"}
                </button>
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="rounded-lg px-3 py-1 text-xs font-medium text-zinc-400 hover:text-zinc-200"
                >
                  Annulla
                </button>
              </div>
            </div>
          ) : (
            <p className="mt-0.5 text-sm text-zinc-100">{formatValue(fact.fact_value)}</p>
          )}
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          <span className="text-xs text-zinc-600">{formatDate(fact.valid_from)}</span>
          {!editing && (
            <button
              type="button"
              onClick={() => setEditing(true)}
              className="text-xs text-indigo-400 hover:text-indigo-300"
            >
              Correggi
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function StabilityBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const color = pct >= 70 ? "bg-emerald-500" : pct >= 40 ? "bg-amber-500" : "bg-red-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-20 rounded-full bg-zinc-700">
        <div className={`h-1.5 rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-zinc-500">{pct}%</span>
    </div>
  );
}

function PreferenceRow({
  pref,
  token,
  onUpdated,
}: {
  pref: Preference;
  token: string;
  onUpdated: (updated: Preference) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [newValue, setNewValue] = useState(formatValue(pref.pref_value));
  const [saving, setSaving] = useState(false);

  async function patch(action: string, value?: unknown) {
    setSaving(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/memory/preferences/${pref.id}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ action, value }),
      });
      if (!res.ok) throw new Error(await res.text());
      const updated: Preference = await res.json();
      onUpdated(updated);
      setEditing(false);
      toast.success(
        action === "pin"
          ? "Preferenza bloccata"
          : action === "forget"
            ? "Preferenza rimossa"
            : "Preferenza corretta",
      );
    } catch {
      toast.error("Errore nell'aggiornamento");
    } finally {
      setSaving(false);
    }
  }

  const classColor = CLASS_COLORS[pref.pref_class] ?? "bg-zinc-800 text-zinc-400";
  const opacity = pref.forgotten ? "opacity-40" : "";

  return (
    <div className={`px-4 py-3 ${opacity}`}>
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${classColor}`}>
              {pref.pref_class}
            </span>
            <span className="text-xs text-zinc-500">
              {SOURCE_LABELS[pref.source_type] ?? pref.source_type}
            </span>
            {pref.pinned && (
              <span className="rounded-full bg-indigo-900/40 px-2 py-0.5 text-xs text-indigo-300">
                bloccata
              </span>
            )}
            {pref.forgotten && (
              <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-xs text-zinc-500">
                dimenticata
              </span>
            )}
          </div>
          <p className="text-xs font-medium uppercase tracking-wide text-zinc-500">
            {pref.pref_key}
          </p>
          {editing ? (
            <div className="mt-2 space-y-2">
              <input
                type="text"
                value={newValue}
                onChange={(e) => setNewValue(e.target.value)}
                className="w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-sm text-zinc-50 outline-none focus:border-indigo-500"
              />
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => patch("correct", newValue)}
                  disabled={saving}
                  className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {saving ? "Salvo…" : "Salva"}
                </button>
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="rounded-lg px-3 py-1 text-xs font-medium text-zinc-400 hover:text-zinc-200"
                >
                  Annulla
                </button>
              </div>
            </div>
          ) : (
            <p className="text-sm text-zinc-100">{formatValue(pref.pref_value)}</p>
          )}
          <StabilityBar value={pref.effective_stability} />
        </div>
        {!editing && (
          <div className="flex shrink-0 flex-col items-end gap-1.5">
            <span className="text-xs text-zinc-600">{formatDate(pref.updated_at)}</span>
            {!pref.forgotten && (
              <>
                {!pref.pinned && (
                  <button
                    type="button"
                    onClick={() => patch("pin")}
                    disabled={saving}
                    className="text-xs text-indigo-400 hover:text-indigo-300 disabled:opacity-50"
                  >
                    Blocca
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setEditing(true)}
                  className="text-xs text-zinc-400 hover:text-zinc-200"
                >
                  Correggi
                </button>
                <button
                  type="button"
                  onClick={() => patch("forget")}
                  disabled={saving}
                  className="text-xs text-red-400 hover:text-red-300 disabled:opacity-50"
                >
                  Dimentica
                </button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function MemoryPage() {
  const router = useRouter();
  const { data: session, isPending } = useSession();
  const [activeTab, setActiveTab] = useState<Tab>("profile");
  const [profile, setProfile] = useState<ProfileEntry[]>([]);
  const [facts, setFacts] = useState<Fact[]>([]);
  const [preferences, setPreferences] = useState<Preference[]>([]);
  const [loading, setLoading] = useState(true);

  const token = session?.session?.token ?? "";

  useEffect(() => {
    if (!isPending && !session) {
      router.push("/login");
    }
  }, [isPending, session, router]);

  useEffect(() => {
    if (!token) return;

    async function load() {
      const headers = { Authorization: `Bearer ${token}` };
      const [profileRes, factsRes, prefsRes] = await Promise.all([
        fetch(`${BACKEND_URL}/api/memory/profile`, { headers }),
        fetch(`${BACKEND_URL}/api/memory/facts`, { headers }),
        fetch(`${BACKEND_URL}/api/memory/preferences`, { headers }),
      ]);
      if (profileRes.ok) setProfile(await profileRes.json());
      if (factsRes.ok) setFacts(await factsRes.json());
      if (prefsRes.ok) setPreferences(await prefsRes.json());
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

  const prefsByClass = preferences.reduce<Record<string, Preference[]>>((acc, p) => {
    if (!acc[p.pref_class]) acc[p.pref_class] = [];
    acc[p.pref_class].push(p);
    return acc;
  }, {});

  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: "profile", label: "Profilo", count: profile.length },
    { id: "facts", label: "Fatti", count: facts.length },
    { id: "preferences", label: "Preferenze", count: preferences.length },
  ];

  return (
    <div className="min-h-screen bg-zinc-950 px-4 py-10 text-zinc-50">
      <div className="mx-auto max-w-2xl space-y-8">
        <div>
          <h1 className="text-2xl font-bold">La mia memoria</h1>
          <p className="mt-1 text-sm text-zinc-400">
            Cosa Caro ricorda di te. Puoi correggere qualsiasi dato errato.
          </p>
        </div>

        <div className="flex gap-1 rounded-xl bg-zinc-900 p-1">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`flex-1 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                activeTab === tab.id
                  ? "bg-zinc-800 text-zinc-50"
                  : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              {tab.label}
              {tab.count !== undefined && tab.count > 0 && (
                <span className="ml-1.5 text-xs text-zinc-500">({tab.count})</span>
              )}
            </button>
          ))}
        </div>

        {activeTab === "profile" && <ProfileSection profile={profile} />}

        {activeTab === "facts" && (
          <section className="space-y-3">
            {facts.length === 0 ? (
              <p className="text-sm text-zinc-500">Nessun fatto estratto ancora.</p>
            ) : (
              <div className="divide-y divide-zinc-800 rounded-xl border border-zinc-800">
                {facts.map((fact) => (
                  <FactRow
                    key={fact.id}
                    fact={fact}
                    token={token}
                    onCorrected={(newFact) =>
                      setFacts((prev) => prev.map((f) => (f.id === fact.id ? newFact : f)))
                    }
                  />
                ))}
              </div>
            )}
          </section>
        )}

        {activeTab === "preferences" && (
          <section className="space-y-6">
            {preferences.length === 0 ? (
              <p className="text-sm text-zinc-500">
                Nessuna preferenza appresa ancora. Dopo qualche conversazione verranno estratte
                automaticamente.
              </p>
            ) : (
              Object.entries(prefsByClass).map(([cls, prefs]) => (
                <div key={cls} className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-400">
                    {cls}
                  </h3>
                  <div className="divide-y divide-zinc-800 rounded-xl border border-zinc-800">
                    {prefs.map((pref) => (
                      <PreferenceRow
                        key={pref.id}
                        pref={pref}
                        token={token}
                        onUpdated={(updated) =>
                          setPreferences((prev) =>
                            prev.map((p) => (p.id === pref.id ? updated : p)),
                          )
                        }
                      />
                    ))}
                  </div>
                </div>
              ))
            )}
          </section>
        )}
      </div>
    </div>
  );
}
