"use client";

/**
 * ProactiveNotifier — app-wide watcher for proactive agent messages.
 *
 * Mounted once in the root layout so it runs on every page (not just the chat).
 * It polls the user's main conversation for new messages tagged
 * `metadata.proactive` and raises a browser Notification for each one, so the
 * user is alerted even when the chat tab is in the background.
 *
 * "For now" scope: uses the Notification API (works while the browser is open,
 * tab can be backgrounded). True Web Push (closed browser) would need a service
 * worker + push server and is intentionally out of scope here.
 */

import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { apiFetch } from "@/lib/api-client";
import { useSession } from "@/lib/auth-client";

const POLL_MS = 15_000;

interface ApiMessage {
  id: string;
  role: string;
  content: string;
  metadata?: { proactive?: boolean; source?: string } | null;
}

export function ProactiveNotifier() {
  const { data: session } = useSession();
  const token = session?.session?.token ?? "";
  const router = useRouter();

  const mainConvId = useRef<string | null>(null);
  const lastSeenId = useRef<string | null>(null);
  const seededRef = useRef(false);

  useEffect(() => {
    if (!token) return;

    // Ask for notification permission once (no-op if already decided).
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      void Notification.requestPermission();
    }

    let cancelled = false;

    async function tick() {
      try {
        // Resolve the main conversation id once.
        if (!mainConvId.current) {
          const conv = await apiFetch<{ id: string }>("/api/conversations/main", { token });
          mainConvId.current = conv.id;
        }

        // Seed lastSeen to the newest existing message so we don't notify history.
        if (!seededRef.current) {
          const msgs = await apiFetch<ApiMessage[]>(
            `/api/conversations/${mainConvId.current}/messages?limit=1`,
            { token },
          );
          if (msgs.length > 0) lastSeenId.current = msgs[msgs.length - 1].id;
          seededRef.current = true;
          return;
        }

        // Poll for messages newer than lastSeen.
        const query = lastSeenId.current ? `after_id=${lastSeenId.current}&limit=20` : "limit=20";
        const msgs = await apiFetch<ApiMessage[]>(
          `/api/conversations/${mainConvId.current}/messages?${query}`,
          { token },
        );
        if (cancelled || msgs.length === 0) return;

        for (const m of msgs) {
          lastSeenId.current = m.id;
          if (m.role !== "assistant" || m.metadata?.proactive !== true) continue;

          const body =
            m.content.replace(/[*_#]/g, "").slice(0, 140).trim() || "Nuovo messaggio";
          if (typeof Notification !== "undefined" && Notification.permission === "granted") {
            const n = new Notification("Caro — nuovo avviso", { body, tag: m.id });
            n.onclick = () => {
              window.focus();
              router.push(`/chat/${mainConvId.current}`);
              n.close();
            };
          }
        }
      } catch {
        // ignore transient polling errors
      }
    }

    void tick();
    const interval = setInterval(tick, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [token, router]);

  return null;
}
