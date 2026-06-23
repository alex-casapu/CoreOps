"use client";

/**
 * Vault page — the Second Brain.
 *
 * Sidebar (notes + tag filter) · markdown editor with [[wikilink]] autocomplete
 * · backlinks / outgoing-links panel with dangling-link "create note" flow.
 *
 * Design ref: docs/second-brain.md (Fase 1).
 */

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useSession } from "@/lib/auth-client";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";
const MAX_CONTENT = 20000;

// ── Types ─────────────────────────────────────────────────────────────────────

type NoteSummary = {
  id: string;
  title: string;
  tags: string[];
  source_type: string;
  archived: boolean;
  updated_at: string;
};

type Link = {
  id: string;
  source_note_id: string;
  target_note_id: string | null;
  link_text: string;
};

type NoteDetail = {
  id: string;
  title: string;
  content: string;
  tags: string[];
  source_type: string;
  archived: boolean;
  created_at: string;
  updated_at: string;
  backlinks: Link[];
  outgoing_links: Link[];
};

type Suggestion = { id: string; title: string };

// ── Helpers ─────────────────────────────────────────────────────────────────

function authHeaders(token: string): HeadersInit {
  return { "Content-Type": "application/json", Authorization: `Bearer ${token}` };
}

/** Find an open `[[` immediately before the cursor and return the query typed
 * after it (or null if the cursor is not inside an unclosed wikilink). */
function activeWikilinkQuery(
  text: string,
  cursor: number,
): { query: string; start: number } | null {
  const open = text.lastIndexOf("[[", cursor - 1);
  if (open === -1) return null;
  const between = text.slice(open + 2, cursor);
  if (between.includes("]]") || between.includes("[[") || between.includes("\n")) return null;
  return { query: between, start: open + 2 };
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function VaultPage() {
  const router = useRouter();
  const { data: session, isPending } = useSession();
  const token = session?.session?.token ?? "";

  const [notes, setNotes] = useState<NoteSummary[]>([]);
  const [activeTag, setActiveTag] = useState<string | null>(null);
  const [selected, setSelected] = useState<NoteDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [view, setView] = useState<"editor" | "graph">("editor");

  // Editor state
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [tagsInput, setTagsInput] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [isNew, setIsNew] = useState(false);

  // Autocomplete state
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [acOpen, setAcOpen] = useState(false);
  const contentRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!isPending && !session) router.push("/login");
  }, [isPending, session, router]);

  const loadNotes = useCallback(async () => {
    if (!token) return;
    const res = await fetch(`${BACKEND_URL}/api/vault/notes`, { headers: authHeaders(token) });
    if (res.ok) setNotes(await res.json());
    setLoading(false);
  }, [token]);

  useEffect(() => {
    loadNotes().catch(() => setLoading(false));
  }, [loadNotes]);

  async function openNote(id: string) {
    const res = await fetch(`${BACKEND_URL}/api/vault/notes/${id}`, {
      headers: authHeaders(token),
    });
    if (!res.ok) {
      toast.error("Nota non trovata");
      return;
    }
    const note: NoteDetail = await res.json();
    setSelected(note);
    setTitle(note.title);
    setContent(note.content);
    setTagsInput(note.tags.join(", "));
    setIsNew(false);
    setDirty(false);
    setView("editor");
  }

  function startNew(prefillTitle = "") {
    setSelected(null);
    setTitle(prefillTitle);
    setContent("");
    setTagsInput("");
    setIsNew(true);
    setDirty(true);
  }

  async function save() {
    if (!title.trim()) {
      toast.error("Il titolo è obbligatorio");
      return;
    }
    if (content.length > MAX_CONTENT) {
      toast.error(`Nota troppo lunga (max ${MAX_CONTENT} caratteri)`);
      return;
    }
    setSaving(true);
    const tags = tagsInput
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    try {
      if (isNew || !selected) {
        const res = await fetch(`${BACKEND_URL}/api/vault/notes`, {
          method: "POST",
          headers: authHeaders(token),
          body: JSON.stringify({ title, content, tags }),
        });
        if (res.status === 409) {
          toast.error("Esiste già una nota con questo titolo");
          return;
        }
        if (!res.ok) throw new Error(await res.text());
        const created: { id: string } = await res.json();
        toast.success("Nota creata");
        await loadNotes();
        await openNote(created.id);
      } else {
        const res = await fetch(`${BACKEND_URL}/api/vault/notes/${selected.id}`, {
          method: "PATCH",
          headers: authHeaders(token),
          body: JSON.stringify({ title, content, tags }),
        });
        if (!res.ok) throw new Error(await res.text());
        toast.success("Nota salvata");
        await loadNotes();
        await openNote(selected.id);
      }
    } catch {
      toast.error("Errore nel salvataggio");
    } finally {
      setSaving(false);
    }
  }

  async function archiveNote() {
    if (!selected) return;
    if (!confirm(`Archiviare la nota "${selected.title}"?`)) return;
    const res = await fetch(`${BACKEND_URL}/api/vault/notes/${selected.id}`, {
      method: "DELETE",
      headers: authHeaders(token),
    });
    if (res.ok) {
      toast.success("Nota archiviata");
      setSelected(null);
      setIsNew(false);
      await loadNotes();
    } else {
      toast.error("Errore");
    }
  }

  // ── Autocomplete ──────────────────────────────────────────────────────────

  async function onContentChange(e: React.ChangeEvent<HTMLTextAreaElement>) {
    const value = e.target.value;
    setContent(value);
    setDirty(true);

    const cursor = e.target.selectionStart ?? value.length;
    const active = activeWikilinkQuery(value, cursor);
    if (!active) {
      setAcOpen(false);
      return;
    }
    const res = await fetch(
      `${BACKEND_URL}/api/vault/notes/autocomplete?q=${encodeURIComponent(active.query)}`,
      { headers: authHeaders(token) },
    );
    if (res.ok) {
      setSuggestions(await res.json());
      setAcOpen(true);
    }
  }

  function applySuggestion(s: Suggestion) {
    const el = contentRef.current;
    if (!el) return;
    const cursor = el.selectionStart ?? content.length;
    const active = activeWikilinkQuery(content, cursor);
    if (!active) return;
    const before = content.slice(0, active.start);
    const after = content.slice(cursor);
    const next = `${before}${s.title}]]${after}`;
    setContent(next);
    setAcOpen(false);
    setDirty(true);
    // Restore focus after the inserted ]]
    requestAnimationFrame(() => {
      const pos = before.length + s.title.length + 2;
      el.focus();
      el.setSelectionRange(pos, pos);
    });
  }

  if (isPending || loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-zinc-950 text-zinc-400">
        Caricamento…
      </div>
    );
  }

  const allTags = Array.from(new Set(notes.flatMap((n) => n.tags))).sort();
  const visibleNotes = activeTag ? notes.filter((n) => n.tags.includes(activeTag)) : notes;

  return (
    <div className="flex h-screen bg-zinc-950 text-zinc-50">
      {/* Sidebar */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-zinc-800">
        <button
          type="button"
          onClick={() => router.push("/home")}
          className="flex items-center gap-1.5 px-4 pt-4 text-sm text-zinc-400 hover:text-zinc-100"
        >
          <span aria-hidden="true">←</span> Indietro
        </button>
        <div className="flex items-center justify-between px-4 py-3">
          <h1 className="text-lg font-bold">Vault</h1>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setView((v) => (v === "graph" ? "editor" : "graph"))}
              title="Mostra il grafo dei collegamenti"
              className={`rounded-lg px-2.5 py-1.5 text-xs font-medium ${
                view === "graph"
                  ? "bg-indigo-600 text-white"
                  : "border border-zinc-700 text-zinc-300 hover:border-zinc-500"
              }`}
            >
              Grafo
            </button>
            <button
              type="button"
              onClick={() => {
                setView("editor");
                startNew();
              }}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
            >
              + Nuova
            </button>
          </div>
        </div>

        {allTags.length > 0 && (
          <div className="flex flex-wrap gap-1.5 px-4 pb-3">
            <button
              type="button"
              onClick={() => setActiveTag(null)}
              className={`rounded-full px-2 py-0.5 text-xs ${
                activeTag === null ? "bg-zinc-700 text-zinc-100" : "bg-zinc-900 text-zinc-500"
              }`}
            >
              tutte
            </button>
            {allTags.map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setActiveTag(t)}
                className={`rounded-full px-2 py-0.5 text-xs ${
                  activeTag === t ? "bg-indigo-900/60 text-indigo-200" : "bg-zinc-900 text-zinc-500"
                }`}
              >
                #{t}
              </button>
            ))}
          </div>
        )}

        <nav className="flex-1 overflow-y-auto px-2 pb-4">
          {visibleNotes.length === 0 ? (
            <p className="px-2 py-4 text-sm text-zinc-600">Nessuna nota. Creane una!</p>
          ) : (
            visibleNotes.map((n) => (
              <button
                key={n.id}
                type="button"
                onClick={() => openNote(n.id)}
                className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-sm ${
                  selected?.id === n.id
                    ? "bg-zinc-800 text-zinc-50"
                    : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                }`}
              >
                <span className="truncate">{n.title}</span>
                {n.source_type === "ai_extracted" && (
                  <span
                    title="Creata automaticamente da Caro"
                    className="shrink-0 rounded-full bg-sky-900/40 px-1.5 py-0.5 text-[10px] font-medium text-sky-300"
                  >
                    auto
                  </span>
                )}
              </button>
            ))
          )}
        </nav>
      </aside>

      {/* Editor / Graph */}
      <main className="flex flex-1 flex-col overflow-y-auto">
        {view === "graph" ? (
          <VaultGraph token={token} onOpenNote={openNote} />
        ) : !selected && !isNew ? (
          <div className="flex flex-1 items-center justify-center text-zinc-600">
            Seleziona una nota o creane una nuova.
          </div>
        ) : (
          <div className="mx-auto w-full max-w-3xl space-y-4 p-8">
            <input
              type="text"
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                setDirty(true);
              }}
              placeholder="Titolo della nota"
              className="w-full bg-transparent text-2xl font-bold text-zinc-50 outline-none placeholder:text-zinc-700"
            />

            <input
              type="text"
              value={tagsInput}
              onChange={(e) => {
                setTagsInput(e.target.value);
                setDirty(true);
              }}
              placeholder="tag separati da virgola (es. lavoro, idee)"
              className="w-full bg-transparent text-sm text-zinc-400 outline-none placeholder:text-zinc-700"
            />

            <div className="relative">
              <textarea
                ref={contentRef}
                value={content}
                onChange={onContentChange}
                placeholder="Scrivi in markdown. Usa [[Titolo]] per collegare un'altra nota."
                rows={18}
                className="w-full resize-none rounded-xl border border-zinc-800 bg-zinc-900/50 p-4 font-mono text-sm text-zinc-100 outline-none focus:border-indigo-600"
              />
              {acOpen && suggestions.length > 0 && (
                <ul className="absolute z-10 mt-1 max-h-48 w-64 overflow-y-auto rounded-lg border border-zinc-700 bg-zinc-900 shadow-xl">
                  {suggestions.map((s) => (
                    <li key={s.id}>
                      <button
                        type="button"
                        onClick={() => applySuggestion(s)}
                        className="block w-full px-3 py-2 text-left text-sm text-zinc-300 hover:bg-zinc-800"
                      >
                        {s.title}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="flex items-center justify-between">
              <span
                className={`text-xs ${content.length > MAX_CONTENT ? "text-red-400" : "text-zinc-600"}`}
              >
                {content.length} / {MAX_CONTENT}
              </span>
              <div className="flex gap-2">
                {selected && (
                  <button
                    type="button"
                    onClick={archiveNote}
                    className="rounded-lg px-3 py-1.5 text-xs font-medium text-red-400 hover:text-red-300"
                  >
                    Archivia
                  </button>
                )}
                <button
                  type="button"
                  onClick={save}
                  disabled={saving || !dirty}
                  className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
                >
                  {saving ? "Salvo…" : "Salva"}
                </button>
              </div>
            </div>

            {selected && (
              <LinksPanel
                detail={selected}
                notes={notes}
                onOpen={openNote}
                onCreateDangling={(t) => startNew(t)}
              />
            )}
          </div>
        )}
      </main>
    </div>
  );
}

// ── Graph view ────────────────────────────────────────────────────────────────

type GraphNode = { id: string; title: string; tags: string[] };
type GraphEdge = { source: string; target: string; link_text: string };
type Pos = { x: number; y: number };

const GRAPH_W = 900;
const GRAPH_H = 640;

const TAG_COLORS: Record<string, string> = {
  profilo: "#818cf8",
  persona: "#818cf8",
  interesse: "#34d399",
  progetto: "#fbbf24",
  tratto: "#f472b6",
  obiettivo: "#f87171",
  strumento: "#22d3ee",
  file: "#a78bfa",
  indice: "#facc15",
};

function nodeColor(tags: string[]): string {
  for (const t of tags) {
    const c = TAG_COLORS[t.toLowerCase()];
    if (c) return c;
  }
  return "#71717a";
}

/** Force-directed layout (Fruchterman-Reingold lite), computed once per dataset. */
function layoutGraph(nodes: GraphNode[], edges: GraphEdge[]): Record<string, Pos> {
  const n = nodes.length;
  if (n === 0) return {};
  const area = GRAPH_W * GRAPH_H;
  const k = Math.sqrt(area / n) * 1.0;
  const pos: Record<string, Pos> = {};
  // Deterministic initial placement on a circle.
  nodes.forEach((node, i) => {
    const a = (2 * Math.PI * i) / n;
    pos[node.id] = {
      x: GRAPH_W / 2 + Math.cos(a) * GRAPH_W * 0.3,
      y: GRAPH_H / 2 + Math.sin(a) * GRAPH_H * 0.3,
    };
  });
  const idx = new Map(nodes.map((nd) => [nd.id, nd.id]));
  const validEdges = edges.filter((e) => idx.has(e.source) && idx.has(e.target));

  let temp = GRAPH_W / 8;
  const iterations = 250;
  for (let it = 0; it < iterations; it++) {
    const disp: Record<string, Pos> = {};
    for (const nd of nodes) disp[nd.id] = { x: 0, y: 0 };

    // Repulsion between every pair.
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const a = pos[nodes[i].id];
        const b = pos[nodes[j].id];
        let dx = a.x - b.x;
        let dy = a.y - b.y;
        let dist = Math.hypot(dx, dy) || 0.01;
        if (dist < 0.01) {
          dx = (Math.random() - 0.5) * 0.1;
          dy = (Math.random() - 0.5) * 0.1;
          dist = 0.01;
        }
        const force = (k * k) / dist;
        const ux = (dx / dist) * force;
        const uy = (dy / dist) * force;
        disp[nodes[i].id].x += ux;
        disp[nodes[i].id].y += uy;
        disp[nodes[j].id].x -= ux;
        disp[nodes[j].id].y -= uy;
      }
    }
    // Attraction along edges.
    for (const e of validEdges) {
      const a = pos[e.source];
      const b = pos[e.target];
      const dx = a.x - b.x;
      const dy = a.y - b.y;
      const dist = Math.hypot(dx, dy) || 0.01;
      const force = (dist * dist) / k;
      const ux = (dx / dist) * force;
      const uy = (dy / dist) * force;
      disp[e.source].x -= ux;
      disp[e.source].y -= uy;
      disp[e.target].x += ux;
      disp[e.target].y += uy;
    }
    // Apply, capped by temperature.
    for (const nd of nodes) {
      const d = disp[nd.id];
      const len = Math.hypot(d.x, d.y) || 0.01;
      pos[nd.id].x += (d.x / len) * Math.min(len, temp);
      pos[nd.id].y += (d.y / len) * Math.min(len, temp);
    }
    temp *= 0.96;
  }

  // Normalize to fit the viewport with padding.
  const xs = nodes.map((nd) => pos[nd.id].x);
  const ys = nodes.map((nd) => pos[nd.id].y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const pad = 60;
  const sx = (GRAPH_W - 2 * pad) / Math.max(1, maxX - minX);
  const sy = (GRAPH_H - 2 * pad) / Math.max(1, maxY - minY);
  const s = Math.min(sx, sy);
  for (const nd of nodes) {
    pos[nd.id] = {
      x: pad + (pos[nd.id].x - minX) * s,
      y: pad + (pos[nd.id].y - minY) * s,
    };
  }
  return pos;
}

function VaultGraph({ token, onOpenNote }: { token: string; onOpenNote: (id: string) => void }) {
  const [nodes, setNodes] = useState<GraphNode[]>([]);
  const [edges, setEdges] = useState<GraphEdge[]>([]);
  const [positions, setPositions] = useState<Record<string, Pos>>({});
  const [loading, setLoading] = useState(true);
  const [hover, setHover] = useState<string | null>(null);
  // Pan/zoom transform applied to the whole graph.
  const [viewT, setViewT] = useState({ x: 0, y: 0, k: 1 });
  const panRef = useRef<{ x: number; y: number; vx: number; vy: number } | null>(null);

  // Neighbours of the hovered node (for highlight + label declutter).
  const neighbours = (() => {
    if (!hover) return new Set<string>();
    const s = new Set<string>([hover]);
    for (const e of edges) {
      if (e.source === hover) s.add(e.target);
      if (e.target === hover) s.add(e.source);
    }
    return s;
  })();
  const showAllLabels = nodes.length <= 14;

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch(`${BACKEND_URL}/api/vault/graph`, { headers: authHeaders(token) });
        if (!res.ok) throw new Error();
        const data: { nodes: GraphNode[]; edges: GraphEdge[] } = await res.json();
        if (cancelled) return;
        setNodes(data.nodes);
        setEdges(data.edges);
        setPositions(layoutGraph(data.nodes, data.edges));
      } catch {
        if (!cancelled) toast.error("Errore nel caricamento del grafo");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token]);

  if (loading) {
    return (
      <div className="flex flex-1 items-center justify-center text-zinc-500">Carico il grafo…</div>
    );
  }
  if (nodes.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-2 text-center text-zinc-500">
        <p className="text-3xl">🕸️</p>
        <p className="text-sm">Nessuna nota nel grafo. Crea note e collegale con [[Titolo]].</p>
      </div>
    );
  }

  function onWheel(e: React.WheelEvent) {
    e.preventDefault();
    setViewT((v) => {
      const k = Math.min(3, Math.max(0.3, v.k * (e.deltaY < 0 ? 1.12 : 0.89)));
      // Zoom toward the graph center to keep it roughly stable.
      const cx = GRAPH_W / 2;
      const cy = GRAPH_H / 2;
      return { k, x: cx - (cx - v.x) * (k / v.k), y: cy - (cy - v.y) * (k / v.k) };
    });
  }
  function onPanStart(e: React.MouseEvent) {
    panRef.current = { x: e.clientX, y: e.clientY, vx: viewT.x, vy: viewT.y };
  }
  function onPanMove(e: React.MouseEvent) {
    const p = panRef.current;
    if (!p) return;
    setViewT((v) => ({ ...v, x: p.vx + (e.clientX - p.x), y: p.vy + (e.clientY - p.y) }));
  }
  function onPanEnd() {
    panRef.current = null;
  }

  return (
    <div className="flex flex-1 flex-col p-4">
      <div className="mb-2 flex items-center justify-between text-xs text-zinc-500">
        <span>
          Collegamenti tra le note · clicca un nodo per aprirlo · rotella per zoom, trascina per
          spostare
        </span>
        <button
          type="button"
          onClick={() => setViewT({ x: 0, y: 0, k: 1 })}
          className="rounded border border-zinc-700 px-2 py-0.5 hover:border-zinc-500"
        >
          Reset vista
        </button>
      </div>
      <div className="flex-1 overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900/40">
        <svg
          viewBox={`0 0 ${GRAPH_W} ${GRAPH_H}`}
          className="h-full w-full cursor-grab active:cursor-grabbing"
          role="img"
          aria-label="Grafo dei collegamenti tra note"
          onWheel={onWheel}
          onMouseDown={onPanStart}
          onMouseMove={onPanMove}
          onMouseUp={onPanEnd}
          onMouseLeave={onPanEnd}
        >
          <title>Grafo dei collegamenti tra note</title>
          <g transform={`translate(${viewT.x},${viewT.y}) scale(${viewT.k})`}>
            {edges.map((e, i) => {
              const a = positions[e.source];
              const b = positions[e.target];
              if (!a || !b) return null;
              const active = hover === e.source || hover === e.target;
              const dim = hover !== null && !active;
              return (
                <line
                  // biome-ignore lint/suspicious/noArrayIndexKey: edges have no stable id here
                  key={i}
                  x1={a.x}
                  y1={a.y}
                  x2={b.x}
                  y2={b.y}
                  stroke={active ? "#818cf8" : "#3f3f46"}
                  strokeWidth={active ? 2 : 1}
                  opacity={dim ? 0.15 : 1}
                />
              );
            })}
            {nodes.map((nd) => {
              const p = positions[nd.id];
              if (!p) return null;
              const isHover = hover === nd.id;
              const near = hover === null || neighbours.has(nd.id);
              const color = nodeColor(nd.tags);
              const showLabel =
                isHover || (showAllLabels && hover === null) || (hover !== null && near);
              return (
                // biome-ignore lint/a11y/useSemanticElements: SVG node can't be a <button>; role is intentional
                <g
                  key={nd.id}
                  transform={`translate(${p.x},${p.y})`}
                  className="cursor-pointer"
                  role="button"
                  tabIndex={0}
                  aria-label={`Apri nota ${nd.title}`}
                  opacity={near ? 1 : 0.25}
                  onMouseEnter={() => setHover(nd.id)}
                  onMouseLeave={() => setHover(null)}
                  onMouseDown={(e) => e.stopPropagation()}
                  onClick={() => onOpenNote(nd.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onOpenNote(nd.id);
                    }
                  }}
                >
                  <circle
                    r={isHover ? 13 : 9}
                    fill={color}
                    stroke="#e4e4e7"
                    strokeWidth={isHover ? 2 : 0}
                  />
                  {showLabel && (
                    <text
                      x={0}
                      y={-15}
                      textAnchor="middle"
                      className="select-none"
                      fill={isHover ? "#f4f4f5" : "#a1a1aa"}
                      fontSize={12}
                    >
                      {nd.title.length > 24 ? `${nd.title.slice(0, 24)}…` : nd.title}
                    </text>
                  )}
                </g>
              );
            })}
          </g>
        </svg>
      </div>
    </div>
  );
}

// ── Links panel ─────────────────────────────────────────────────────────────

function LinksPanel({
  detail,
  notes,
  onOpen,
  onCreateDangling,
}: {
  detail: NoteDetail;
  notes: NoteSummary[];
  onOpen: (id: string) => void;
  onCreateDangling: (title: string) => void;
}) {
  const titleById = new Map(notes.map((n) => [n.id, n.title]));

  return (
    <div className="space-y-5 border-t border-zinc-800 pt-5">
      {/* Outgoing */}
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">
          Collegamenti in uscita
        </h3>
        {detail.outgoing_links.length === 0 ? (
          <p className="text-sm text-zinc-600">Nessun collegamento.</p>
        ) : (
          <ul className="space-y-1">
            {detail.outgoing_links.map((link) =>
              link.target_note_id ? (
                <li key={link.id}>
                  <button
                    type="button"
                    onClick={() => onOpen(link.target_note_id as string)}
                    className="text-sm text-indigo-400 hover:text-indigo-300"
                  >
                    [[{link.link_text}]]
                  </button>
                </li>
              ) : (
                <li key={link.id} className="flex items-center gap-2">
                  <span className="text-sm text-zinc-500">[[{link.link_text}]]</span>
                  <span className="rounded-full bg-amber-900/40 px-2 py-0.5 text-xs text-amber-300">
                    non risolto
                  </span>
                  <button
                    type="button"
                    onClick={() => onCreateDangling(link.link_text)}
                    className="text-xs text-indigo-400 hover:text-indigo-300"
                  >
                    crea
                  </button>
                </li>
              ),
            )}
          </ul>
        )}
      </section>

      {/* Backlinks */}
      <section>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">
          Backlink ({detail.backlinks.length})
        </h3>
        {detail.backlinks.length === 0 ? (
          <p className="text-sm text-zinc-600">Nessuna nota collega questa.</p>
        ) : (
          <ul className="space-y-1">
            {detail.backlinks.map((link) => {
              // "link obsoleto" when the source's link text no longer matches this title.
              const stale = link.link_text !== detail.title;
              return (
                <li key={link.id} className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onOpen(link.source_note_id)}
                    className="text-sm text-indigo-400 hover:text-indigo-300"
                  >
                    ← {titleById.get(link.source_note_id) ?? "nota"}
                  </button>
                  {stale && (
                    <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-xs text-zinc-500">
                      link obsoleto: [[{link.link_text}]]
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
