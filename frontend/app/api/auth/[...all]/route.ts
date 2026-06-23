/**
 * Better Auth catch-all route handler.
 *
 * All requests to /api/auth/* are forwarded to Better Auth.
 * This includes:
 *   POST /api/auth/sign-up/email
 *   POST /api/auth/sign-in/email
 *   POST /api/auth/sign-out
 *   GET  /api/auth/session
 *   ...and any other endpoints Better Auth exposes
 */

import { toNextJsHandler } from "better-auth/next-js";
import { auth } from "@/lib/auth";

export const { GET, POST, PATCH, PUT, DELETE } = toNextJsHandler(auth);
