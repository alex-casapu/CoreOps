"use client";

/**
 * /chat — Redirect to the main persistent conversation.
 *
 * Non esiste più una lista di conversazioni come schermata principale.
 * Questa route risolve il conversation ID principale e fa redirect.
 */

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useSession } from "@/lib/auth-client";

const B = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

export default function ChatRedirectPage() {
  const { data: session, isPending } = useSession();
  const router = useRouter();
  const token = session?.session?.token ?? "";

  useEffect(() => {
    if (isPending) return;
    if (!session) {
      router.push("/login?next=/chat");
      return;
    }
    if (!token) return;

    fetch(`${B}/api/conversations/main`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((r) => r.json() as Promise<{ id: string }>)
      .then(({ id }) => router.replace(`/chat/${id}`))
      .catch(() => router.replace("/home"));
  }, [isPending, session, token, router]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-zinc-950">
      <p className="text-zinc-500 text-sm animate-pulse">Apertura conversazione…</p>
    </div>
  );
}
