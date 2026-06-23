import Link from "next/link";

/**
 * Landing page — mostrata ai visitatori non autenticati.
 * Gli utenti autenticati vengono reindirizzati a /home da proxy.ts.
 */
export default function LandingPage() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-zinc-950 text-zinc-50 px-6">
      <div className="max-w-sm w-full text-center space-y-8">
        <div className="flex flex-col items-center gap-3">
          <div className="h-14 w-14 rounded-2xl bg-indigo-500 flex items-center justify-center shadow-xl shadow-indigo-500/25">
            <span className="text-2xl font-bold text-white">C</span>
          </div>
          <div>
            <h1 className="text-3xl font-bold tracking-tight">Caro</h1>
            <p className="text-zinc-400 text-sm mt-1">Il tuo chief of staff digitale</p>
          </div>
        </div>

        <div className="space-y-2.5 text-left">
          {[
            "Briefing mattutino personalizzato",
            "Email, calendario e Slack in un posto solo",
            "Azioni approvate da te, eseguite da me",
          ].map((line) => (
            <div key={line} className="flex items-center gap-2.5 text-sm text-zinc-400">
              <span className="text-indigo-400 flex-shrink-0">✓</span>
              <span>{line}</span>
            </div>
          ))}
        </div>

        <div className="flex flex-col gap-3">
          <Link
            href="/signup"
            className="rounded-xl bg-indigo-500 px-6 py-3 text-sm font-semibold text-white hover:bg-indigo-400 transition-colors shadow-lg shadow-indigo-500/20"
          >
            Inizia gratis
          </Link>
          <Link
            href="/login"
            className="rounded-xl border border-zinc-800 px-6 py-3 text-sm font-medium text-zinc-400 hover:border-zinc-600 hover:text-zinc-200 transition-colors"
          >
            Accedi
          </Link>
        </div>
      </div>
    </div>
  );
}
