/**
 * Client-side Better Auth instance.
 *
 * Import `authClient` in React components / Next.js client components to
 * call auth methods (signIn, signUp, signOut, useSession, etc.).
 *
 * The base URL defaults to the current origin so the client automatically
 * hits `/api/auth/*` in both dev and production.
 */

import { createAuthClient } from "better-auth/react";

export const authClient = createAuthClient({
  baseURL: process.env.NEXT_PUBLIC_APP_URL ?? "http://localhost:3000",
});

// Re-export convenience hooks and actions for use in components
export const { signIn, signUp, signOut, useSession, getSession } = authClient;
