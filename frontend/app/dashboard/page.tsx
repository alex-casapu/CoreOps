/**
 * Dashboard — protected route (proxy.ts redirects unauthenticated users).
 *
 * Server Component: fetches user profile from the FastAPI backend using
 * the session token forwarded in the cookie.
 */

import { cookies } from "next/headers";
import Link from "next/link";
import { SignOutButton } from "./_components/sign-out-button";

interface UserProfile {
  id: string;
  email: string;
  name: string;
  tenant_id: string;
  role: string;
}

async function getMe(sessionToken: string): Promise<UserProfile | null> {
  const apiUrl = process.env.BACKEND_URL ?? "http://localhost:8000";
  try {
    const res = await fetch(`${apiUrl}/api/me`, {
      headers: { Authorization: `Bearer ${sessionToken}` },
      cache: "no-store",
    });
    if (!res.ok) return null;
    return res.json() as Promise<UserProfile>;
  } catch {
    return null;
  }
}

export default async function DashboardPage() {
  const cookieStore = await cookies();
  // Better Auth session token cookie (plain or __Secure- prefixed in HTTPS)
  const sessionToken =
    cookieStore.get("better-auth.session_token")?.value ??
    cookieStore.get("__Secure-better-auth.session_token")?.value;

  const user = sessionToken ? await getMe(sessionToken) : null;

  return (
    <div className="flex min-h-screen flex-col bg-zinc-950 text-zinc-50">
      {/* Top bar */}
      <header className="flex items-center justify-between border-b border-zinc-800 px-6 py-4">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-indigo-500">
            <span className="text-sm font-bold text-white">C</span>
          </div>
          <span className="font-semibold">Caro</span>
        </div>
        <SignOutButton />
      </header>

      {/* Main content */}
      <main className="flex-1 p-8">
        <div className="mx-auto max-w-4xl space-y-8">
          {/* Welcome card */}
          <div className="rounded-2xl border border-zinc-800 bg-zinc-900 p-6">
            <h1 className="text-xl font-semibold">
              {user ? `Welcome, ${user.name} 👋` : "Welcome to Caro"}
            </h1>
            {user && (
              <div className="mt-4 space-y-1 text-sm text-zinc-400">
                <p>
                  <span className="text-zinc-300">Email:</span> {user.email}
                </p>
                <p>
                  <span className="text-zinc-300">Role:</span>{" "}
                  <span className="capitalize">{user.role}</span>
                </p>
                <p>
                  <span className="text-zinc-300">Tenant:</span>{" "}
                  <span className="font-mono text-xs">{user.tenant_id}</span>
                </p>
              </div>
            )}
            {!user && (
              <p className="mt-2 text-sm text-zinc-400">
                Backend not available — session data will appear once the API is running.
              </p>
            )}
          </div>

          {/* Chat CTA */}
          <Link
            href="/chat"
            className="flex items-center gap-3 rounded-2xl border border-indigo-800/50 bg-indigo-950/40 p-5 transition hover:border-indigo-600/60 hover:bg-indigo-950/60"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600">
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
            </div>
            <div>
              <p className="font-medium text-zinc-100">Open chat</p>
              <p className="text-sm text-zinc-400">Start a conversation with Caro</p>
            </div>
          </Link>

          {/* Second Brain vault */}
          <Link
            href="/vault"
            className="flex items-center gap-3 rounded-2xl border border-zinc-800 bg-zinc-900 p-5 transition hover:border-zinc-600 hover:bg-zinc-800/60"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-700">
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
                <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
              </svg>
            </div>
            <div>
              <p className="font-medium text-zinc-100">Second Brain</p>
              <p className="text-sm text-zinc-400">Note collegate che Caro legge e scrive</p>
            </div>
          </Link>

          {/* Email connectors */}
          <Link
            href="/settings/connectors"
            className="flex items-center gap-3 rounded-2xl border border-zinc-800 bg-zinc-900 p-5 transition hover:border-zinc-600 hover:bg-zinc-800/60"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-700">
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <rect width="20" height="16" x="2" y="4" rx="2" />
                <path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7" />
              </svg>
            </div>
            <div>
              <p className="font-medium text-zinc-100">Email connectors</p>
              <p className="text-sm text-zinc-400">Connect Gmail, Outlook, or IMAP</p>
            </div>
          </Link>

          {/* Custom skills */}
          <Link
            href="/skills"
            className="flex items-center gap-3 rounded-2xl border border-zinc-800 bg-zinc-900 p-5 transition hover:border-zinc-600 hover:bg-zinc-800/60"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-700">
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <polyline points="16 18 22 12 16 6" />
                <polyline points="8 6 2 12 8 18" />
              </svg>
            </div>
            <div>
              <p className="font-medium text-zinc-100">Custom skills</p>
              <p className="text-sm text-zinc-400">Author Python skills for Caro to use</p>
            </div>
          </Link>

          {/* Documents */}
          <Link
            href="/documents"
            className="flex items-center gap-3 rounded-2xl border border-zinc-800 bg-zinc-900 p-5 transition hover:border-zinc-600 hover:bg-zinc-800/60"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-700">
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                <polyline points="14 2 14 8 20 8" />
              </svg>
            </div>
            <div>
              <p className="font-medium text-zinc-100">Documenti</p>
              <p className="text-sm text-zinc-400">Deck, Word, PDF e note create da Caro</p>
            </div>
          </Link>

          {/* Admin: cost dashboard */}
          <Link
            href="/admin/costs"
            className="flex items-center gap-3 rounded-2xl border border-zinc-800 bg-zinc-900 p-5 transition hover:border-zinc-600 hover:bg-zinc-800/60"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-700">
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <line x1="12" y1="1" x2="12" y2="23" />
                <path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6" />
              </svg>
            </div>
            <div>
              <p className="font-medium text-zinc-100">Dashboard Costi LLM</p>
              <p className="text-sm text-zinc-400">Monitoraggio spesa OpenRouter</p>
            </div>
          </Link>

          {/* Onboarding shortcut */}
          <Link
            href="/onboarding"
            className="flex items-center gap-3 rounded-2xl border border-zinc-800 bg-zinc-900 p-5 transition hover:border-zinc-600 hover:bg-zinc-800/60"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-700">
              <svg
                xmlns="http://www.w3.org/2000/svg"
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <circle cx="12" cy="12" r="10" />
                <path d="M12 8v4l3 3" />
              </svg>
            </div>
            <div>
              <p className="font-medium text-zinc-100">Configura Caro</p>
              <p className="text-sm text-zinc-400">Wizard di onboarding — analisi iniziale mail</p>
            </div>
          </Link>

          {/* Week indicator */}
          <div className="inline-flex items-center gap-2 rounded-full border border-zinc-800 bg-zinc-900 px-4 py-2 text-sm text-zinc-400">
            <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
            Week 6 — Calendar, Onboarding, Dashboard
          </div>
        </div>
      </main>
    </div>
  );
}
