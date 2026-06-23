"use client";

/**
 * /verify-email — shown after email signup.
 *
 * Instructs the user to check their inbox. In development, the verification
 * URL is logged to the Next.js console instead of being emailed (no RESEND_API_KEY needed).
 */

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";

// useSearchParams() requires a Suspense boundary at build time
// (https://nextjs.org/docs/messages/missing-suspense-with-csr-bailout).
export default function VerifyEmailPage() {
  return (
    <Suspense fallback={null}>
      <VerifyEmailContent />
    </Suspense>
  );
}

function VerifyEmailContent() {
  const searchParams = useSearchParams();
  const email = searchParams.get("email") ?? "your inbox";

  return (
    <div className="flex min-h-screen items-center justify-center bg-zinc-950 px-4">
      <div className="w-full max-w-sm space-y-6 text-center">
        {/* Icon */}
        <div className="flex flex-col items-center gap-4">
          <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-indigo-500/10 text-4xl">
            ✉️
          </div>
          <div className="space-y-1">
            <h1 className="text-2xl font-bold text-zinc-50">Check your inbox</h1>
            <p className="text-sm text-zinc-400">We&apos;ve sent a verification link to</p>
            <p className="font-medium text-zinc-200">{email}</p>
          </div>
        </div>

        {/* Instructions */}
        <div className="rounded-xl border border-zinc-800 bg-zinc-900 p-4 text-left space-y-2">
          <p className="text-sm text-zinc-300 font-medium">What to do next:</p>
          <ol className="text-sm text-zinc-400 space-y-1 list-decimal list-inside">
            <li>Open the email from Caro</li>
            <li>Click the &quot;Verify email&quot; button</li>
            <li>You&apos;ll be redirected to your dashboard</li>
          </ol>
        </div>

        {/* Dev hint */}
        <p className="text-xs text-zinc-600">
          No email received?{" "}
          <span className="text-zinc-500">
            In development, check the Next.js terminal for the verification URL.
          </span>
        </p>

        <Link href="/login" className="inline-block text-sm text-indigo-400 hover:text-indigo-300">
          ← Back to sign in
        </Link>
      </div>
    </div>
  );
}
