"use client";

/**
 * Skills page — lets the user author, edit, and delete their own reusable
 * Python skills (the same skills the agent can save via `skill_save`).
 *
 * A skill is a named block of Python code with an optional JSON parameter
 * schema. Once saved it is exposed to the agent as a `skill_<name>` tool on the
 * next turn. Backend: /api/skills (see caro.custom_skills.router).
 */

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { useSession } from "@/lib/auth-client";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

// ── Types ─────────────────────────────────────────────────────────────────────

type Skill = {
  id: string;
  skill_name: string;
  description: string;
  code: string;
  parameters_schema: Record<string, unknown>;
  execution_count: number;
  last_executed_at: string | null;
  created_at: string;
  updated_at: string;
};

// ── Helpers ───────────────────────────────────────────────────────────────────

function formatDate(iso: string | null): string {
  if (!iso) return "mai";
  return new Date(iso).toLocaleDateString("it-IT", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

/** Parse the parameters-schema textarea; empty → {}. Returns null on invalid JSON. */
function parseSchema(raw: string): Record<string, unknown> | null {
  const trimmed = raw.trim();
  if (!trimmed) return {};
  try {
    const parsed = JSON.parse(trimmed);
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return null;
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

// ── Editor (shared by create + edit) ────────────────────────────────────────────

type DraftFields = {
  skill_name: string;
  description: string;
  code: string;
  schemaText: string;
};

function SkillEditor({
  initial,
  nameEditable,
  submitLabel,
  onCancel,
  onSubmit,
}: {
  initial: DraftFields;
  nameEditable: boolean;
  submitLabel: string;
  onCancel: () => void;
  onSubmit: (fields: DraftFields) => Promise<void>;
}) {
  const [skillName, setSkillName] = useState(initial.skill_name);
  const [description, setDescription] = useState(initial.description);
  const [code, setCode] = useState(initial.code);
  const [schemaText, setSchemaText] = useState(initial.schemaText);
  const [saving, setSaving] = useState(false);

  async function handleSubmit() {
    if (nameEditable && !skillName.trim()) {
      toast.error("Il nome è obbligatorio");
      return;
    }
    if (!description.trim() || !code.trim()) {
      toast.error("Descrizione e codice sono obbligatori");
      return;
    }
    if (parseSchema(schemaText) === null) {
      toast.error("Parameters schema: JSON non valido (deve essere un oggetto)");
      return;
    }
    setSaving(true);
    try {
      await onSubmit({ skill_name: skillName, description, code, schemaText });
    } finally {
      setSaving(false);
    }
  }

  const inputCls =
    "w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-sm text-zinc-50 outline-none focus:border-indigo-500";

  return (
    <div className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
      {nameEditable && (
        <div>
          <span className="block text-xs font-medium uppercase tracking-wide text-zinc-500">
            Nome (lettere minuscole, numeri, underscore)
          </span>
          <input
            type="text"
            value={skillName}
            onChange={(e) => setSkillName(e.target.value)}
            placeholder="es. fetch_weather"
            className={`mt-1 ${inputCls}`}
          />
        </div>
      )}
      <div>
        <span className="block text-xs font-medium uppercase tracking-wide text-zinc-500">
          Descrizione
        </span>
        <input
          type="text"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Cosa fa lo skill"
          className={`mt-1 ${inputCls}`}
        />
      </div>
      <div>
        <span className="block text-xs font-medium uppercase tracking-wide text-zinc-500">
          Codice Python
        </span>
        <textarea
          value={code}
          onChange={(e) => setCode(e.target.value)}
          rows={8}
          placeholder={"# Gli argomenti vengono iniettati come variabili.\nprint('ciao')"}
          className={`mt-1 font-mono ${inputCls}`}
        />
      </div>
      <div>
        <span className="block text-xs font-medium uppercase tracking-wide text-zinc-500">
          Parameters schema (JSON, opzionale)
        </span>
        <textarea
          value={schemaText}
          onChange={(e) => setSchemaText(e.target.value)}
          rows={4}
          placeholder={'{\n  "type": "object",\n  "properties": {}\n}'}
          className={`mt-1 font-mono ${inputCls}`}
        />
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={handleSubmit}
          disabled={saving}
          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          {saving ? "Salvo…" : submitLabel}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg px-3 py-1.5 text-xs font-medium text-zinc-400 hover:text-zinc-200"
        >
          Annulla
        </button>
      </div>
    </div>
  );
}

// ── Skill row ───────────────────────────────────────────────────────────────────

function SkillRow({
  skill,
  token,
  onUpdated,
  onDeleted,
}: {
  skill: Skill;
  token: string;
  onUpdated: (s: Skill) => void;
  onDeleted: (id: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);

  async function handleUpdate(fields: DraftFields) {
    const res = await fetch(`${BACKEND_URL}/api/skills/${skill.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        description: fields.description,
        code: fields.code,
        parameters_schema: parseSchema(fields.schemaText),
      }),
    });
    if (!res.ok) {
      toast.error("Errore nel salvataggio");
      return;
    }
    onUpdated(await res.json());
    setEditing(false);
    toast.success("Skill aggiornato");
  }

  async function handleDelete() {
    if (!confirm(`Eliminare lo skill "${skill.skill_name}"?`)) return;
    setBusy(true);
    try {
      const res = await fetch(`${BACKEND_URL}/api/skills/${skill.id}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error();
      onDeleted(skill.id);
      toast.success("Skill eliminato");
    } catch {
      toast.error("Errore nell'eliminazione");
    } finally {
      setBusy(false);
    }
  }

  if (editing) {
    return (
      <div className="px-4 py-3">
        <SkillEditor
          initial={{
            skill_name: skill.skill_name,
            description: skill.description,
            code: skill.code,
            schemaText: JSON.stringify(skill.parameters_schema ?? {}, null, 2),
          }}
          nameEditable={false}
          submitLabel="Salva"
          onCancel={() => setEditing(false)}
          onSubmit={handleUpdate}
        />
      </div>
    );
  }

  return (
    <div className="px-4 py-3">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <p className="font-mono text-sm text-indigo-300">skill_{skill.skill_name}</p>
          <p className="mt-0.5 text-sm text-zinc-100">{skill.description}</p>
          <p className="mt-1 text-xs text-zinc-600">
            Eseguito {skill.execution_count}× · ultima: {formatDate(skill.last_executed_at)}
          </p>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <button
            type="button"
            onClick={() => setEditing(true)}
            className="text-xs text-zinc-400 hover:text-zinc-200"
          >
            Modifica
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
      </div>
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function SkillsPage() {
  const router = useRouter();
  const { data: session, isPending } = useSession();
  const [skills, setSkills] = useState<Skill[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);

  const token = session?.session?.token ?? "";

  useEffect(() => {
    if (!isPending && !session) router.push("/login");
  }, [isPending, session, router]);

  useEffect(() => {
    if (!token) return;
    async function load() {
      const res = await fetch(`${BACKEND_URL}/api/skills`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) setSkills(await res.json());
      setLoading(false);
    }
    load().catch(() => setLoading(false));
  }, [token]);

  async function handleCreate(fields: DraftFields) {
    const res = await fetch(`${BACKEND_URL}/api/skills`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({
        skill_name: fields.skill_name,
        description: fields.description,
        code: fields.code,
        parameters_schema: parseSchema(fields.schemaText),
      }),
    });
    if (!res.ok) {
      const detail = await res
        .json()
        .then((d) => d.detail as string)
        .catch(() => "Errore nella creazione");
      toast.error(typeof detail === "string" ? detail : "Errore nella creazione");
      return;
    }
    const created: Skill = await res.json();
    setSkills((prev) =>
      [...prev, created].sort((a, b) => a.skill_name.localeCompare(b.skill_name)),
    );
    setCreating(false);
    toast.success("Skill creato");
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
      <div className="mx-auto max-w-2xl space-y-8">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold">Le mie skill</h1>
            <p className="mt-1 text-sm text-zinc-400">
              Skill Python riutilizzabili. Una volta salvate diventano strumenti che l'agente può
              usare nelle conversazioni.
            </p>
          </div>
          {!creating && (
            <button
              type="button"
              onClick={() => setCreating(true)}
              className="shrink-0 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-500"
            >
              + Nuova skill
            </button>
          )}
        </div>

        {creating && (
          <SkillEditor
            initial={{ skill_name: "", description: "", code: "", schemaText: "" }}
            nameEditable
            submitLabel="Crea"
            onCancel={() => setCreating(false)}
            onSubmit={handleCreate}
          />
        )}

        {skills.length === 0 ? (
          <p className="text-sm text-zinc-500">
            Nessuna skill ancora. Creane una con "+ Nuova skill".
          </p>
        ) : (
          <div className="divide-y divide-zinc-800 rounded-xl border border-zinc-800">
            {skills.map((skill) => (
              <SkillRow
                key={skill.id}
                skill={skill}
                token={token}
                onUpdated={(updated) =>
                  setSkills((prev) => prev.map((s) => (s.id === updated.id ? updated : s)))
                }
                onDeleted={(id) => setSkills((prev) => prev.filter((s) => s.id !== id))}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
