"use client";

/**
 * /settings/connectors — Manage email provider connections.
 *
 * Shows Gmail, Outlook (OAuth), and IMAP (password-based) connectors.
 * Loads current status from GET /api/connectors/status.
 */

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { signOut, useSession } from "@/lib/auth-client";

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

interface ConnectorStatus {
  provider: string;
  status: string;
  connected: boolean;
  scopes: string[];
}

type ImapPreset = "custom" | "yahoo" | "icloud" | "fastmail" | "zoho" | "proton";

const IMAP_PRESETS: Record<
  ImapPreset,
  { imap_host: string; imap_port: number; smtp_host: string; smtp_port: number }
> = {
  custom: { imap_host: "", imap_port: 993, smtp_host: "", smtp_port: 587 },
  yahoo: {
    imap_host: "imap.mail.yahoo.com",
    imap_port: 993,
    smtp_host: "smtp.mail.yahoo.com",
    smtp_port: 587,
  },
  icloud: {
    imap_host: "imap.mail.me.com",
    imap_port: 993,
    smtp_host: "smtp.mail.me.com",
    smtp_port: 587,
  },
  fastmail: {
    imap_host: "imap.fastmail.com",
    imap_port: 993,
    smtp_host: "smtp.fastmail.com",
    smtp_port: 587,
  },
  zoho: { imap_host: "imap.zoho.eu", imap_port: 993, smtp_host: "smtp.zoho.eu", smtp_port: 587 },
  proton: { imap_host: "127.0.0.1", imap_port: 1143, smtp_host: "127.0.0.1", smtp_port: 1025 },
};

function ConnectedBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-900/50 px-2.5 py-0.5 text-xs font-medium text-emerald-400 ring-1 ring-emerald-500/30">
      <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
      Connected
    </span>
  );
}

function NotConnectedBadge() {
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-zinc-800 px-2.5 py-0.5 text-xs font-medium text-zinc-400 ring-1 ring-zinc-700">
      Not connected
    </span>
  );
}

export default function ConnectorsPage() {
  const router = useRouter();
  const { data: session, isPending } = useSession();
  const token = session?.session?.token ?? "";

  async function handleSignOut() {
    await signOut();
    router.push("/login");
    router.refresh();
  }

  const [connectors, setConnectors] = useState<ConnectorStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Composio state
  const [composioApiKey, setComposioApiKey] = useState("");
  const [composioSaving, setComposioSaving] = useState(false);
  const [composioError, setComposioError] = useState<string | null>(null);
  const [composioApps, setComposioApps] = useState<string[]>([]);

  // IMAP form state
  const [preset, setPreset] = useState<ImapPreset>("custom");
  const [imapHost, setImapHost] = useState("");
  const [imapPort, setImapPort] = useState(993);
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState(587);
  const [imapUser, setImapUser] = useState("");
  const [imapPass, setImapPass] = useState("");
  const [imapSaving, setImapSaving] = useState(false);
  const [imapError, setImapError] = useState<string | null>(null);
  const [imapSuccess, setImapSuccess] = useState(false);

  // Read ?connected=<provider> or ?error=<provider>:<msg> from URL
  const [justConnected, setJustConnected] = useState<string | null>(null);
  const [oauthError, setOauthError] = useState<string | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const connected = params.get("connected");
    const errorParam = params.get("error");

    if (connected) {
      // If we were opened as a popup by the chat page, signal back and close.
      if (window.opener && !window.opener.closed) {
        window.opener.postMessage({ type: "connector_connected", provider: connected }, "*");
        window.close();
        return;
      }
      // Otherwise show the success banner in-page.
      setJustConnected(connected);
      window.history.replaceState({}, "", "/settings/connectors");
    } else if (errorParam) {
      // e.g. "slack:Slack token exchange failed: invalid_code"
      const colonIdx = errorParam.indexOf(":");
      const msg = colonIdx !== -1 ? errorParam.slice(colonIdx + 1) : errorParam;
      setOauthError(msg);
      window.history.replaceState({}, "", "/settings/connectors");
    }
  }, []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: justConnected intentionally triggers re-fetch after OAuth redirect / IMAP save
  useEffect(() => {
    if (!token) return;
    setLoading(true);
    fetch(`${BACKEND_URL}/api/connectors/status`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status}`);
        return r.json() as Promise<ConnectorStatus[]>;
      })
      .then((data) => {
        setConnectors(data);
        setLoading(false);
      })
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : "Unknown error");
        setLoading(false);
      });
  }, [token, justConnected]);

  function isConnected(provider: string) {
    return connectors.some((c) => c.provider === provider && c.connected);
  }

  async function handleOAuthConnect(provider: "google" | "outlook" | "slack") {
    try {
      const r = await fetch(`${BACKEND_URL}/api/connectors/${provider}/authorize`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!r.ok) {
        let detail = `${r.status}`;
        try {
          detail = ((await r.json()) as { detail?: string }).detail ?? detail;
        } catch {
          /* non-JSON error body */
        }
        setError(`Failed to start ${provider} OAuth: ${detail}`);
        return;
      }
      const { url } = (await r.json()) as { url?: string };
      if (!url) {
        setError(`Failed to start ${provider} OAuth: no redirect URL returned`);
        return;
      }
      window.location.href = url;
    } catch {
      setError(`Failed to start ${provider} OAuth`);
    }
  }

  /** Google is connected if we have a unified 'google' connector OR legacy gmail/gcal. */
  function isGoogleConnected() {
    return connectors.some((c) => ["google", "gmail", "gcal"].includes(c.provider) && c.connected);
  }

  function handlePresetChange(p: ImapPreset) {
    setPreset(p);
    const defaults = IMAP_PRESETS[p];
    setImapHost(defaults.imap_host);
    setImapPort(defaults.imap_port);
    setSmtpHost(defaults.smtp_host);
    setSmtpPort(defaults.smtp_port);
  }

  async function handleComposioConnect(e: React.FormEvent) {
    e.preventDefault();
    setComposioSaving(true);
    setComposioError(null);
    try {
      const res = await fetch(`${BACKEND_URL}/api/connectors/composio/connect`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ api_key: composioApiKey }),
      });
      if (!res.ok) {
        const body = (await res.json()) as { detail?: string };
        throw new Error(body.detail ?? `Error ${res.status}`);
      }
      setJustConnected("composio");
      const appsRes = await fetch(`${BACKEND_URL}/api/connectors/composio/apps`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (appsRes.ok) {
        const data = (await appsRes.json()) as { connected_apps: string[] };
        setComposioApps(data.connected_apps);
      }
      setComposioApiKey("");
    } catch (err: unknown) {
      setComposioError(err instanceof Error ? err.message : "Connection failed");
    } finally {
      setComposioSaving(false);
    }
  }

  async function handleComposioDisconnect() {
    try {
      await fetch(`${BACKEND_URL}/api/connectors/composio/disconnect`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });
      setComposioApps([]);
      setJustConnected(null);
      // Trigger connector list refresh
      setLoading(true);
      const r = await fetch(`${BACKEND_URL}/api/connectors/status`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (r.ok) setConnectors((await r.json()) as ConnectorStatus[]);
      setLoading(false);
    } catch {
      setComposioError("Disconnect failed");
    }
  }

  async function handleImapConnect(e: React.FormEvent) {
    e.preventDefault();
    setImapSaving(true);
    setImapError(null);
    setImapSuccess(false);

    try {
      const res = await fetch(`${BACKEND_URL}/api/connectors/imap/connect`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          imap_host: imapHost,
          imap_port: imapPort,
          smtp_host: smtpHost,
          smtp_port: smtpPort,
          username: imapUser,
          password: imapPass,
          provider_hint: preset === "custom" ? "" : preset,
        }),
      });

      if (!res.ok) {
        const body = (await res.json()) as { detail?: string };
        throw new Error(body.detail ?? `Error ${res.status}`);
      }

      setImapSuccess(true);
      // Refresh connector list
      setJustConnected("imap");
    } catch (err: unknown) {
      setImapError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setImapSaving(false);
    }
  }

  if (isPending || loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-zinc-950">
        <p className="text-zinc-400 text-sm">Loading…</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-50">
      <div className="mx-auto max-w-2xl px-4 py-12">
        <div className="flex items-center justify-between mb-6">
          <button
            type="button"
            onClick={() => router.push("/home")}
            className="text-sm text-zinc-400 hover:text-zinc-100 transition-colors"
          >
            ← Home
          </button>
          <button
            type="button"
            onClick={handleSignOut}
            className="rounded-lg border border-zinc-700 px-3 py-1.5 text-sm text-zinc-300 transition hover:border-zinc-500 hover:text-zinc-50"
          >
            Logout
          </button>
        </div>
        <h1 className="text-2xl font-semibold mb-1">Connectors</h1>
        <p className="text-zinc-400 text-sm mb-8">
          Connect your accounts so Caro can read and act on your behalf.
        </p>

        {justConnected && (
          <div className="mb-6 rounded-lg bg-emerald-900/30 border border-emerald-500/30 px-4 py-3 text-sm text-emerald-300">
            Successfully connected <span className="font-medium capitalize">{justConnected}</span>.
          </div>
        )}

        {oauthError && (
          <div className="mb-6 rounded-lg bg-red-900/30 border border-red-500/30 px-4 py-3 text-sm text-red-300">
            <span className="font-semibold">Errore OAuth:</span> {oauthError}
          </div>
        )}

        {error && (
          <div className="mb-6 rounded-lg bg-red-900/30 border border-red-500/30 px-4 py-3 text-sm text-red-300">
            {error}
          </div>
        )}

        {/* Google (unified — Gmail + Calendar) */}
        <section className="mb-4 rounded-xl border border-zinc-800 bg-zinc-900 p-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-medium">Google</h2>
              <p className="text-zinc-400 text-xs mt-0.5">Gmail · Calendar · Google OAuth 2.0</p>
            </div>
            <div className="flex items-center gap-3">
              {isGoogleConnected() ? <ConnectedBadge /> : <NotConnectedBadge />}
              <button
                type="button"
                onClick={() => handleOAuthConnect("google")}
                className="rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-700 transition-colors"
              >
                {isGoogleConnected() ? "Reconnect" : "Connect"}
              </button>
            </div>
          </div>
        </section>

        {/* Outlook */}
        <section className="mb-4 rounded-xl border border-zinc-800 bg-zinc-900 p-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-medium">Outlook / Teams</h2>
              <p className="text-zinc-400 text-xs mt-0.5">Microsoft Graph API — OAuth 2.0</p>
            </div>
            <div className="flex items-center gap-3">
              {isConnected("outlook") ? <ConnectedBadge /> : <NotConnectedBadge />}
              <button
                type="button"
                onClick={() => handleOAuthConnect("outlook")}
                className="rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-700 transition-colors"
              >
                {isConnected("outlook") ? "Reconnect" : "Connect"}
              </button>
            </div>
          </div>
        </section>

        {/* Slack */}
        <section className="mb-4 rounded-xl border border-zinc-800 bg-zinc-900 p-5">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-medium">Slack</h2>
              <p className="text-zinc-400 text-xs mt-0.5">Slack OAuth 2.0</p>
            </div>
            <div className="flex items-center gap-3">
              {isConnected("slack") ? <ConnectedBadge /> : <NotConnectedBadge />}
              <button
                type="button"
                onClick={() => handleOAuthConnect("slack")}
                className="rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-700 transition-colors"
              >
                {isConnected("slack") ? "Reconnect" : "Connect"}
              </button>
            </div>
          </div>
        </section>

        {/* IMAP */}
        <section className="rounded-xl border border-zinc-800 bg-zinc-900 p-5">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="font-medium">IMAP / SMTP</h2>
              <p className="text-zinc-400 text-xs mt-0.5">
                Yahoo, iCloud, Fastmail, Zoho, ProtonMail Bridge, or any IMAP provider
              </p>
            </div>
            {isConnected("imap") ? <ConnectedBadge /> : <NotConnectedBadge />}
          </div>

          <form onSubmit={handleImapConnect} className="space-y-3">
            {/* Preset selector */}
            <div>
              <label htmlFor="imap-preset" className="block text-xs text-zinc-400 mb-1">
                Provider preset
              </label>
              <select
                id="imap-preset"
                value={preset}
                onChange={(e) => handlePresetChange(e.target.value as ImapPreset)}
                className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-1 focus:ring-zinc-500"
              >
                <option value="custom">Custom</option>
                <option value="yahoo">Yahoo Mail</option>
                <option value="icloud">iCloud Mail</option>
                <option value="fastmail">Fastmail</option>
                <option value="zoho">Zoho Mail</option>
                <option value="proton">ProtonMail Bridge</option>
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="imap-host" className="block text-xs text-zinc-400 mb-1">
                  IMAP host
                </label>
                <input
                  id="imap-host"
                  type="text"
                  value={imapHost}
                  onChange={(e) => setImapHost(e.target.value)}
                  placeholder="imap.example.com"
                  required
                  className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-zinc-500"
                />
              </div>
              <div>
                <label htmlFor="imap-port" className="block text-xs text-zinc-400 mb-1">
                  IMAP port
                </label>
                <input
                  id="imap-port"
                  type="number"
                  value={imapPort}
                  onChange={(e) => setImapPort(Number(e.target.value))}
                  required
                  className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-1 focus:ring-zinc-500"
                />
              </div>
              <div>
                <label htmlFor="smtp-host" className="block text-xs text-zinc-400 mb-1">
                  SMTP host
                </label>
                <input
                  id="smtp-host"
                  type="text"
                  value={smtpHost}
                  onChange={(e) => setSmtpHost(e.target.value)}
                  placeholder="smtp.example.com"
                  required
                  className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-zinc-500"
                />
              </div>
              <div>
                <label htmlFor="smtp-port" className="block text-xs text-zinc-400 mb-1">
                  SMTP port
                </label>
                <input
                  id="smtp-port"
                  type="number"
                  value={smtpPort}
                  onChange={(e) => setSmtpPort(Number(e.target.value))}
                  required
                  className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 focus:outline-none focus:ring-1 focus:ring-zinc-500"
                />
              </div>
            </div>

            <div>
              <label htmlFor="imap-user" className="block text-xs text-zinc-400 mb-1">
                Email address / username
              </label>
              <input
                id="imap-user"
                type="email"
                value={imapUser}
                onChange={(e) => setImapUser(e.target.value)}
                placeholder="you@example.com"
                required
                className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-zinc-500"
              />
            </div>

            <div>
              <label htmlFor="imap-pass" className="block text-xs text-zinc-400 mb-1">
                Password / app password
              </label>
              <input
                id="imap-pass"
                type="password"
                value={imapPass}
                onChange={(e) => setImapPass(e.target.value)}
                placeholder="App-specific password recommended"
                required
                className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-zinc-500"
              />
            </div>

            {imapError && <p className="text-xs text-red-400">{imapError}</p>}
            {imapSuccess && (
              <p className="text-xs text-emerald-400">IMAP connected successfully.</p>
            )}

            <button
              type="submit"
              disabled={imapSaving}
              className="w-full rounded-lg bg-zinc-100 px-4 py-2 text-sm font-medium text-zinc-900 hover:bg-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {imapSaving ? "Connecting…" : "Save IMAP settings"}
            </button>
          </form>
        </section>

        {/* Composio */}
        <section className="mt-4 rounded-xl border border-zinc-800 bg-zinc-900 p-5">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="font-medium">Composio</h2>
              <p className="text-zinc-400 text-xs mt-0.5">
                100+ OAuth integrations via Composio API key
              </p>
            </div>
            {isConnected("composio") ? <ConnectedBadge /> : <NotConnectedBadge />}
          </div>

          {isConnected("composio") ? (
            <div className="space-y-3">
              {composioApps.length > 0 && (
                <div>
                  <p className="text-xs text-zinc-400 mb-1.5">Connected apps</p>
                  <div className="flex flex-wrap gap-1.5">
                    {composioApps.map((app) => (
                      <span
                        key={app}
                        className="inline-flex items-center rounded-full bg-zinc-800 px-2.5 py-0.5 text-xs font-medium text-zinc-300 ring-1 ring-zinc-700"
                      >
                        {app}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {composioError && <p className="text-xs text-red-400">{composioError}</p>}
              <button
                type="button"
                onClick={handleComposioDisconnect}
                className="rounded-lg bg-red-900/40 px-3 py-1.5 text-xs font-medium text-red-300 hover:bg-red-900/60 transition-colors ring-1 ring-red-500/30"
              >
                Disconnect Composio
              </button>
            </div>
          ) : (
            <form onSubmit={handleComposioConnect} className="space-y-3">
              <div>
                <label htmlFor="composio-api-key" className="block text-xs text-zinc-400 mb-1">
                  Composio API key
                </label>
                <input
                  id="composio-api-key"
                  type="password"
                  value={composioApiKey}
                  onChange={(e) => setComposioApiKey(e.target.value)}
                  placeholder="Paste your Composio API key"
                  required
                  className="w-full rounded-lg bg-zinc-800 border border-zinc-700 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-600 focus:outline-none focus:ring-1 focus:ring-zinc-500"
                />
                <p className="mt-1 text-xs text-zinc-500">
                  Find your key at app.composio.dev → Settings → API Keys
                </p>
              </div>
              {composioError && <p className="text-xs text-red-400">{composioError}</p>}
              <button
                type="submit"
                disabled={composioSaving}
                className="w-full rounded-lg bg-zinc-100 px-4 py-2 text-sm font-medium text-zinc-900 hover:bg-white transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {composioSaving ? "Connecting…" : "Connect Composio"}
              </button>
            </form>
          )}
        </section>
      </div>
    </div>
  );
}
