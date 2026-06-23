/**
 * Next.js 16 proxy (formerly "middleware").
 *
 * Protects /dashboard/* — redirects unauthenticated requests to /login.
 * Authentication is validated in full in server components / API routes;
 * here we only check for cookie presence to avoid importing the full auth stack.
 *
 * The `edge` runtime is NOT supported in Next.js 16 proxy — runs on nodejs.
 */

import { getSessionCookie } from "better-auth/cookies";
import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

const PROTECTED_PATHS =
  /^\/(home|dashboard|chat|onboarding|admin|memory|vault|inbox-actions)(\/.*)?$/;
const AUTH_PATHS = /^\/(login|signup|verify-email)(\/.*)?$/;

export function proxy(request: NextRequest): NextResponse {
  const { pathname } = request.nextUrl;
  const sessionToken = getSessionCookie(request);

  // Authenticated user hitting /login or /signup → send to /home (new main screen)
  if (AUTH_PATHS.test(pathname) && sessionToken) {
    return NextResponse.redirect(new URL("/home", request.url));
  }

  // Unauthenticated user hitting a protected path → send to login
  if (PROTECTED_PATHS.test(pathname) && !sessionToken) {
    const loginUrl = new URL("/login", request.url);
    loginUrl.searchParams.set("next", pathname);
    return NextResponse.redirect(loginUrl);
  }

  // /dashboard → redirect to /home (kept for backward compat)
  if (pathname === "/dashboard" && sessionToken) {
    return NextResponse.redirect(new URL("/home", request.url));
  }

  return NextResponse.next();
}

export const config = {
  // Run on all paths except Next.js internals and static assets
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.png$).*)"],
};
