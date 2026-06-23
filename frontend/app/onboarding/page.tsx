"use client";

/**
 * /onboarding — Prima conversazione con l'agente.
 *
 * Non è un wizard, non ci sono form separati.
 * L'agente fa le domande giuste in sequenza; l'utente risponde
 * attraverso chip selezionabili o testo libero.
 * I bottoni OAuth appaiono dentro le bubble dell'agente.
 *
 * Al termine: POST /api/onboarding/start → redirect a /home.
 */

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useSession } from "@/lib/auth-client";

const B = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

// ── Types ─────────────────────────────────────────────────────────────────────

type InputType = "text" | "chips" | "oauth_google" | "oauth_slack" | "none";

interface Step {
  id: string;
  /** May contain {name} placeholder filled at render time */
  message: string;
  inputType: InputType;
  chips?: string[];
  fieldKey: string;
  optional?: boolean;
  /** If set, skip this step if the condition resolves to true */
  skipIf?: (answers: Answers) => boolean;
}

interface Answers {
  name_role: string;
  email_provider: string;
  google_connected: boolean;
  calendar_provider: string;
  messaging_provider: string;
  slack_connected: boolean;
  key_contacts: string;
  digest_freq: string;
}

// ── Onboarding script ─────────────────────────────────────────────────────────

const STEPS: Step[] = [
  {
    id: "intro",
    message:
      'Ciao! Sono Caro, il tuo chief of staff digitale.\n\nPrima di tutto — come ti chiami e qual è il tuo ruolo? (es. "Marco, CEO di Acme")',
    inputType: "text",
    fieldKey: "name_role",
  },
  {
    id: "email",
    message: "Perfetto{name}! Per aiutarti con le email ho bisogno di sapere quale provider usi.",
    inputType: "chips",
    chips: ["Gmail", "Outlook", "iCloud", "Fastmail", "Altro"],
    fieldKey: "email_provider",
  },
  {
    id: "connect_google",
    message:
      "{email_provider} — ottima scelta. Autorizzami ad accedere in sola lettura: copre sia Gmail che Google Calendar in un'unica schermata. Ci vogliono 30 secondi.",
    inputType: "oauth_google",
    fieldKey: "google_connected",
    optional: true,
    skipIf: (a) => !["Gmail", "Google"].includes(a.email_provider),
  },
  {
    id: "calendar",
    message: "Per il calendario, cosa usi?",
    inputType: "chips",
    chips: [
      "Google Calendar",
      "Outlook Calendar",
      "Apple Calendar",
      "Altro",
      "Non uso il calendario",
    ],
    fieldKey: "calendar_provider",
    skipIf: (a) => a.google_connected, // already covered by Google OAuth
  },
  {
    id: "messaging",
    message: "Per la messaggistica con il team, cosa usi principalmente?",
    inputType: "chips",
    chips: ["Slack", "Microsoft Teams", "WhatsApp", "Telegram", "Altro", "Non uso"],
    fieldKey: "messaging_provider",
  },
  {
    id: "connect_slack",
    message:
      "Connettimi a Slack così posso leggere e scrivere messaggi per te — autorizzazione in 30 secondi.",
    inputType: "oauth_slack",
    fieldKey: "slack_connected",
    optional: true,
    skipIf: (a) => a.messaging_provider !== "Slack",
  },
  {
    id: "contacts",
    message: "Chi sono le 3–5 persone più importanti con cui lavori? (nomi e ruoli, uno per riga)",
    inputType: "text",
    fieldKey: "key_contacts",
    optional: true,
  },
  {
    id: "digest",
    message: "Ultima domanda — con che frequenza vuoi il briefing giornaliero?",
    inputType: "chips",
    chips: ["Ogni mattina", "Solo giorni lavorativi", "Settimanale"],
    fieldKey: "digest_freq",
  },
  {
    id: "done",
    message:
      "Perfetto{name}! Sto analizzando le ultime 6 settimane di attività per costruire il tuo profilo. Ci vorrà un paio di minuti — nel frattempo puoi già iniziare a usarmi.",
    inputType: "none",
    fieldKey: "",
  },
];

// ── Helpers ───────────────────────────────────────────────────────────────────

function fillMessage(template: string, answers: Answers): string {
  const firstName = answers.name_role.split(/[,\s]/)[0];
  return template
    .replace("{name}", firstName ? `, ${firstName}` : "")
    .replace("{email_provider}", answers.email_provider || "il tuo provider");
}

// ── Sub-components ────────────────────────────────────────────────────────────

function AgentBubble({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2.5">
      <div className="flex-shrink-0 h-7 w-7 rounded-lg bg-indigo-500 flex items-center justify-center mt-0.5">
        <span className="text-xs font-bold text-white">C</span>
      </div>
      <div className="max-w-[85%] rounded-2xl rounded-tl-sm bg-zinc-800 border border-zinc-700 px-4 py-3 text-sm text-zinc-100 leading-relaxed whitespace-pre-wrap">
        {children}
      </div>
    </div>
  );
}

function UserBubble({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[80%] rounded-2xl rounded-tr-sm bg-indigo-600 px-4 py-3 text-sm text-white leading-relaxed whitespace-pre-wrap">
        {children}
      </div>
    </div>
  );
}

function Typing() {
  return (
    <div className="flex items-start gap-2.5">
      <div className="flex-shrink-0 h-7 w-7 rounded-lg bg-indigo-500 flex items-center justify-center">
        <span className="text-xs font-bold text-white">C</span>
      </div>
      <div className="rounded-2xl rounded-tl-sm bg-zinc-800 border border-zinc-700 px-4 py-3">
        <div className="flex gap-1 items-center h-4">
          {[0, 1, 2].map((i) => (
            <span
              key={i}
              className="h-1.5 w-1.5 rounded-full bg-zinc-500 animate-bounce"
              style={{ animationDelay: `${i * 0.15}s` }}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

// ── OAuthInline ───────────────────────────────────────────────────────────────

function OAuthInline({
  provider,
  token,
  onConnected,
  onSkip,
}: {
  provider: "google" | "slack";
  token: string;
  onConnected: () => void;
  onSkip: () => void;
}) {
  const [connecting, setConnecting] = useState(false);

  function connect() {
    setConnecting(true);
    fetch(`${B}/api/connectors/${provider}/authorize`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => r.json() as Promise<{ url: string }>)
      .then(({ url }) => {
        const popup = window.open(url, `${provider}_oauth`, "width=600,height=700,popup=1");
        if (!popup) {
          window.location.href = url;
          return;
        }
        const handler = (e: MessageEvent) => {
          if (e.data?.type === "connector_connected") {
            window.removeEventListener("message", handler);
            setConnecting(false);
            onConnected();
          }
        };
        window.addEventListener("message", handler);
      })
      .catch(() => {
        toast.error(`Impossibile avviare ${provider} OAuth`);
        setConnecting(false);
      });
  }

  const label = provider === "google" ? "Collega con Google" : "Collega Slack";
  const icon =
    provider === "google" ? (
      <svg width="14" height="14" viewBox="0 0 18 18" aria-hidden="true">
        <path
          fill="#4285F4"
          d="M17.64 9.2c0-.637-.057-1.251-.164-1.84H9v3.481h4.844a4.14 4.14 0 0 1-1.796 2.716v2.259h2.908c1.702-1.567 2.684-3.875 2.684-6.615Z"
        />
        <path
          fill="#34A853"
          d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 0 0 9 18Z"
        />
        <path
          fill="#FBBC05"
          d="M3.964 10.71A5.41 5.41 0 0 1 3.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 0 0 0 9c0 1.452.348 2.827.957 4.042l3.007-2.332Z"
        />
        <path
          fill="#EA4335"
          d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 0 0 .957 4.958L3.964 6.29C4.672 4.163 6.656 3.58 9 3.58Z"
        />
      </svg>
    ) : (
      <svg width="14" height="14" viewBox="0 0 24 24" fill="white" aria-hidden="true">
        <path d="M5.042 15.165a2.528 2.528 0 0 1-2.52 2.523A2.528 2.528 0 0 1 0 15.165a2.527 2.527 0 0 1 2.522-2.52h2.52v2.52zM6.313 15.165a2.527 2.527 0 0 1 2.521-2.52 2.527 2.527 0 0 1 2.521 2.52v6.313A2.528 2.528 0 0 1 8.834 24a2.528 2.528 0 0 1-2.521-2.522v-6.313z" />
      </svg>
    );

  return (
    <div className="mt-3 bg-zinc-900 border border-zinc-700 rounded-xl p-3 flex flex-col gap-2.5">
      <p className="text-xs text-zinc-400">
        {provider === "google"
          ? "Solo lettura · Gmail + Calendar · Nessuna modifica senza approvazione"
          : "Lettura e scrittura · Solo canali autorizzati"}
      </p>
      <div className="flex gap-2 flex-wrap">
        <button
          type="button"
          onClick={connect}
          disabled={connecting}
          className="flex items-center gap-2 rounded-lg bg-zinc-100 text-zinc-900 text-xs font-semibold px-3 py-2 hover:bg-white transition-colors disabled:opacity-60"
        >
          {icon}
          {connecting ? "Apertura…" : label}
        </button>
        <button
          type="button"
          onClick={onSkip}
          className="text-xs text-zinc-500 hover:text-zinc-300 underline underline-offset-2 transition-colors"
        >
          Salta per ora
        </button>
      </div>
    </div>
  );
}

// ── Chip selector ─────────────────────────────────────────────────────────────

function ChipSelector({
  options,
  onSelect,
}: {
  options: string[];
  onSelect: (val: string) => void;
}) {
  const [sel, setSel] = useState<string | null>(null);
  return (
    <div className="mt-3 flex flex-wrap gap-2">
      {options.map((opt) => (
        <button
          key={opt}
          type="button"
          // Disable all chips after any selection to prevent stale-closure double-fire
          disabled={sel !== null}
          onClick={() => {
            setSel(opt);
            onSelect(opt);
          }}
          className={`rounded-full px-3.5 py-1.5 text-xs font-medium border transition-colors disabled:cursor-default ${
            sel === opt
              ? "bg-indigo-500 border-indigo-500 text-white"
              : sel !== null
                ? "bg-zinc-800 border-zinc-700 text-zinc-600"
                : "bg-zinc-800 border-zinc-700 text-zinc-300 hover:border-zinc-500"
          }`}
        >
          {opt}
        </button>
      ))}
    </div>
  );
}

// ── Message types rendered in the chat ────────────────────────────────────────

type ChatItem =
  | { type: "agent"; text: string; stepId: string; interactive?: React.ReactNode }
  | { type: "user"; text: string }
  | { type: "typing" };

// ── Main component ────────────────────────────────────────────────────────────

const DEFAULT_ANSWERS: Answers = {
  name_role: "",
  email_provider: "",
  google_connected: false,
  calendar_provider: "",
  messaging_provider: "",
  slack_connected: false,
  key_contacts: "",
  digest_freq: "Ogni mattina",
};

export default function OnboardingPage() {
  const { data: session, isPending } = useSession();
  const router = useRouter();
  const token = session?.session?.token ?? "";

  const [items, setItems] = useState<ChatItem[]>([]);
  const [stepIndex, setStepIndex] = useState(0);
  const [answers, setAnswers] = useState<Answers>(DEFAULT_ANSWERS);
  const [textInput, setTextInput] = useState("");
  const [inputActive, setInputActive] = useState(false);
  const [_oauthActive, setOauthActive] = useState(false);
  const [_chipsActive, setChipsActive] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [done, setDone] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // ── redirect if not logged in ───────────────────────────────────────────────
  useEffect(() => {
    if (!isPending && !session) router.push("/login?next=/onboarding");
  }, [isPending, session, router]);

  // ── scroll to bottom on new items ─────────────────────────────────────────
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, []);

  // ── advance to the next non-skipped step ──────────────────────────────────
  function nextStep(currentAnswers: Answers, fromIndex: number) {
    let idx = fromIndex + 1;
    while (idx < STEPS.length && STEPS[idx].skipIf?.(currentAnswers)) {
      idx++;
    }
    if (idx >= STEPS.length) return;
    showStep(idx, currentAnswers);
  }

  // ── show a step: add typing indicator, then agent bubble ─────────────────
  function showStep(idx: number, currentAnswers: Answers) {
    const step = STEPS[idx];
    setStepIndex(idx);
    setInputActive(false);
    setChipsActive(false);
    setOauthActive(false);

    // Typing indicator
    setItems((prev) => [...prev, { type: "typing" }]);

    setTimeout(
      () => {
        const text = fillMessage(step.message, currentAnswers);

        let interactive: React.ReactNode = null;

        if (step.inputType === "chips" && step.chips) {
          interactive = (
            <ChipSelector
              options={step.chips}
              onSelect={(val) => handleChipSelect(val, idx, currentAnswers)}
            />
          );
        }

        if (step.inputType === "oauth_google") {
          interactive = (
            <OAuthInline
              provider="google"
              token={token}
              onConnected={() => handleOAuthDone("google", idx, currentAnswers)}
              onSkip={() => handleOAuthSkip(idx, currentAnswers)}
            />
          );
        }

        if (step.inputType === "oauth_slack") {
          interactive = (
            <OAuthInline
              provider="slack"
              token={token}
              onConnected={() => handleOAuthDone("slack", idx, currentAnswers)}
              onSkip={() => handleOAuthSkip(idx, currentAnswers)}
            />
          );
        }

        setItems((prev) => [
          ...prev.filter((i) => i.type !== "typing"),
          { type: "agent", text, stepId: step.id, interactive },
        ]);

        if (step.inputType === "text") setInputActive(true);
        if (step.inputType === "chips") setChipsActive(true);
        if (step.inputType === "oauth_google" || step.inputType === "oauth_slack")
          setOauthActive(true);
        if (step.inputType === "none") handleDone(currentAnswers);
      },
      700 + Math.random() * 400,
    );
  }

  // ── handle chip selection ─────────────────────────────────────────────────
  function handleChipSelect(val: string, idx: number, currentAnswers: Answers) {
    // NOTE: do NOT guard on `chipsActive` here — stale closure inside items[]
    // would always read the pre-setState value (false). Double-click protection
    // is handled by ChipSelector's `disabled={sel !== null}`.
    const step = STEPS[idx];
    const updated = { ...currentAnswers, [step.fieldKey]: val };
    setAnswers(updated);
    setChipsActive(false);

    // Hide chips in the bubble (replace with static)
    setItems((prev) =>
      prev.map((item) =>
        item.type === "agent" && item.stepId === step.id ? { ...item, interactive: null } : item,
      ),
    );
    setItems((prev) => [...prev, { type: "user", text: val }]);
    nextStep(updated, idx);
  }

  // ── handle text input ─────────────────────────────────────────────────────
  function handleTextSend() {
    const text = textInput.trim();
    if (!text || !inputActive) return;
    const step = STEPS[stepIndex];
    const updated = { ...answers, [step.fieldKey]: text };
    setAnswers(updated);
    setTextInput("");
    setInputActive(false);
    setItems((prev) => [...prev, { type: "user", text }]);
    nextStep(updated, stepIndex);
  }

  function handleTextKey(e: React.KeyboardEvent) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleTextSend();
    }
  }

  // ── handle OAuth done/skip ────────────────────────────────────────────────
  function handleOAuthDone(provider: "google" | "slack", idx: number, currentAnswers: Answers) {
    const step = STEPS[idx];
    const updated = { ...currentAnswers, [step.fieldKey]: true };
    if (provider === "google") updated.google_connected = true;
    if (provider === "slack") updated.slack_connected = true;
    setAnswers(updated);
    setOauthActive(false);

    setItems((prev) =>
      prev.map((item) =>
        item.type === "agent" && item.stepId === step.id ? { ...item, interactive: null } : item,
      ),
    );
    setItems((prev) => [
      ...prev,
      { type: "user", text: `✓ ${provider === "google" ? "Google" : "Slack"} collegato` },
    ]);
    toast.success(`${provider === "google" ? "Google" : "Slack"} collegato con successo!`);
    nextStep(updated, idx);
  }

  function handleOAuthSkip(idx: number, currentAnswers: Answers) {
    const step = STEPS[idx];
    setOauthActive(false);
    setItems((prev) =>
      prev.map((item) =>
        item.type === "agent" && item.stepId === step.id ? { ...item, interactive: null } : item,
      ),
    );
    setItems((prev) => [...prev, { type: "user", text: "Salto per ora" }]);
    nextStep(currentAnswers, idx);
  }

  // ── final step: submit to backend ─────────────────────────────────────────
  async function handleDone(finalAnswers: Answers) {
    if (submitting) return;
    setSubmitting(true);

    const contacts = finalAnswers.key_contacts
      .split(/[\n,]+/)
      .map((s) => s.trim())
      .filter(Boolean);

    const topics = [finalAnswers.email_provider, finalAnswers.messaging_provider]
      .filter((s) => s && s !== "Altro" && s !== "Non uso")
      .map((s) => s.toLowerCase());

    try {
      await fetch(`${B}/api/onboarding/start`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          key_contacts: contacts,
          main_topics: topics,
          digest_frequency: finalAnswers.digest_freq === "Settimanale" ? "weekly" : "daily",
        }),
      });
    } catch {
      // Silently continue — onboarding can proceed even if this fails
    }

    setDone(true);
    // Small delay so user can read the final message
    setTimeout(() => router.push("/home"), 3000);
  }

  // ── bootstrap: show first step on mount ───────────────────────────────────
  useEffect(() => {
    if (!isPending && session && items.length === 0) {
      // Short delay to feel more natural
      setTimeout(() => showStep(0, answers), 400);
    }
    // biome-ignore lint/correctness/useExhaustiveDependencies: showStep is stable, intentional
  }, [isPending, session, showStep, items.length, answers]);

  // ── render ────────────────────────────────────────────────────────────────

  const totalSteps = STEPS.length;
  const progress = ((stepIndex + 1) / totalSteps) * 100;

  if (isPending) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-zinc-950">
        <p className="text-zinc-500 text-sm animate-pulse">Caricamento…</p>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-zinc-950 text-zinc-50">
      {/* Header */}
      <header className="px-4 py-3 border-b border-zinc-800 flex items-center gap-3">
        <div className="h-7 w-7 rounded-lg bg-indigo-500 flex items-center justify-center flex-shrink-0">
          <span className="text-xs font-bold text-white">C</span>
        </div>
        <div className="flex-1">
          <p className="text-xs text-zinc-500">Setup iniziale</p>
          <div className="mt-1 h-1 bg-zinc-800 rounded-full overflow-hidden">
            <div
              className="h-full bg-indigo-500 rounded-full transition-all duration-500"
              style={{ width: `${progress}%` }}
            />
          </div>
        </div>
      </header>

      {/* Chat area */}
      <div className="flex-1 overflow-y-auto px-4 py-5">
        <div className="max-w-lg mx-auto space-y-4">
          {items.map((item, i) => {
            // biome-ignore lint/suspicious/noArrayIndexKey: chat items are append-only, index is stable
            if (item.type === "typing") return <Typing key={`t${i}`} />;
            // biome-ignore lint/suspicious/noArrayIndexKey: chat items are append-only, index is stable
            if (item.type === "user") return <UserBubble key={`u${i}`}>{item.text}</UserBubble>;
            return (
              <AgentBubble key={`a${item.stepId}`}>
                {item.text}
                {item.interactive}
              </AgentBubble>
            );
          })}

          {done && (
            <div className="text-center py-4">
              <p className="text-xs text-zinc-500 animate-pulse">Sto preparando la tua home…</p>
            </div>
          )}

          <div ref={bottomRef} />
        </div>
      </div>

      {/* Input bar — visible only for text steps */}
      {inputActive && !done && (
        <div className="border-t border-zinc-800 px-4 py-3 bg-zinc-950">
          <div className="max-w-lg mx-auto flex items-end gap-2">
            <textarea
              ref={textareaRef}
              value={textInput}
              onChange={(e) => setTextInput(e.target.value)}
              onKeyDown={handleTextKey}
              placeholder="Rispondi…"
              rows={1}
              className="flex-1 resize-none rounded-2xl border border-zinc-700 bg-zinc-900 px-4 py-3 text-sm text-zinc-50 placeholder-zinc-600 outline-none focus:border-indigo-500 transition-colors"
              style={{ maxHeight: 120 }}
            />
            <button
              type="button"
              onClick={handleTextSend}
              disabled={!textInput.trim()}
              className="h-10 w-10 rounded-full bg-indigo-500 flex items-center justify-center flex-shrink-0 hover:bg-indigo-400 disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="white"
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
      )}
    </div>
  );
}
