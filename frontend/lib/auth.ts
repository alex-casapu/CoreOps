/**
 * Server-side Better Auth configuration.
 *
 * Better Auth manages the auth UI surface (sign-up, sign-in, session cookies).
 * The FastAPI backend validates sessions by reading the ba_sessions table
 * directly — both services share the same Postgres instance.
 *
 * Tables are created by Alembic migrations (not by Better Auth's CLI).
 * Better Auth NEVER auto-migrates at runtime; schema ownership stays with Alembic.
 *
 * Column names use snake_case in Postgres; the `fields` mapping below
 * translates Better Auth's camelCase internal names to the actual DB columns.
 */

import { betterAuth } from "better-auth";
import { Pool } from "pg";
import { Resend } from "resend";

const pool = new Pool({
  connectionString: process.env.DATABASE_URL,
});

const resend = process.env.RESEND_API_KEY ? new Resend(process.env.RESEND_API_KEY) : null;

export const auth = betterAuth({
  /**
   * Pass the pg.Pool directly — Better Auth wraps it in a Kysely
   * PostgresDialect internally.
   */
  database: pool,

  /**
   * Secret for signing session tokens.
   * Must match BETTER_AUTH_SECRET in .env.local.
   */
  secret: process.env.BETTER_AUTH_SECRET,

  baseURL: process.env.BETTER_AUTH_URL ?? "http://localhost:3000",

  emailAndPassword: {
    enabled: true,
    // Disabled for local dev: no SMTP/Resend configured, so the verification
    // email never arrives. Set RESEND_API_KEY and flip back to true for prod.
    requireEmailVerification: false,
  },

  emailVerification: {
    /**
     * Sends a verification link after email signup.
     * Uses Resend when RESEND_API_KEY is set; falls back to console log in dev.
     */
    sendVerificationEmail: async ({
      user,
      url,
    }: {
      user: { email: string; name: string };
      url: string;
    }) => {
      const from = process.env.RESEND_FROM_EMAIL ?? "Caro <onboarding@resend.dev>";

      if (resend) {
        await resend.emails.send({
          from,
          to: user.email,
          subject: "Verify your Caro email address",
          html: `
            <div style="font-family:sans-serif;max-width:480px;margin:0 auto;padding:32px 24px">
              <h2 style="margin:0 0 8px">Verify your email</h2>
              <p style="color:#666;margin:0 0 24px">
                Hi ${user.name}, click the button below to verify your Caro account.
              </p>
              <a href="${url}"
                 style="display:inline-block;background:#6366f1;color:#fff;
                        padding:12px 24px;border-radius:8px;text-decoration:none;
                        font-weight:600">
                Verify email
              </a>
              <p style="color:#999;font-size:12px;margin:24px 0 0">
                Link expires in 24 hours. If you didn't sign up, ignore this email.
              </p>
            </div>
          `,
        });
      } else {
        // Dev fallback — open this URL in the browser to verify
        console.log(
          `[auth] ✉ Verification email for ${user.email}:\n  ${url}\n  (Set RESEND_API_KEY to send real emails)`,
        );
      }
    },
    callbackURL: "/dashboard",
  },

  socialProviders: {
    google: {
      clientId: process.env.GOOGLE_CLIENT_ID ?? "",
      clientSecret: process.env.GOOGLE_CLIENT_SECRET ?? "",
    },
  },

  // ── Table + column name mappings (ba_ prefix, snake_case columns) ──────────

  user: {
    modelName: "ba_users",
    fields: {
      emailVerified: "email_verified",
      createdAt: "created_at",
      updatedAt: "updated_at",
    },
  },

  session: {
    modelName: "ba_sessions",
    fields: {
      userId: "user_id",
      expiresAt: "expires_at",
      ipAddress: "ip_address",
      userAgent: "user_agent",
      createdAt: "created_at",
      updatedAt: "updated_at",
    },
  },

  account: {
    modelName: "ba_accounts",
    fields: {
      userId: "user_id",
      providerId: "provider_id",
      accountId: "account_id",
      accessToken: "access_token",
      refreshToken: "refresh_token",
      idToken: "id_token",
      accessTokenExpiresAt: "access_token_expires_at",
      refreshTokenExpiresAt: "refresh_token_expires_at",
      createdAt: "created_at",
      updatedAt: "updated_at",
    },
  },

  verification: {
    modelName: "ba_verifications",
    fields: {
      expiresAt: "expires_at",
      createdAt: "created_at",
      updatedAt: "updated_at",
    },
  },

  // ── Post-signup hook: provision Tenant + User in the FastAPI backend ────────
  databaseHooks: {
    user: {
      create: {
        /**
         * Fires after Better Auth inserts the ba_users row.
         * Calls the FastAPI internal endpoint to create the application
         * Tenant (Pro plan) and User (owner role) in a single transaction.
         *
         * Idempotent: FastAPI checks for existing auth_user_id before inserting.
         */
        after: async (baUser) => {
          const backendUrl = process.env.BACKEND_URL ?? "http://localhost:8000";
          const internalKey = process.env.INTERNAL_API_KEY ?? "dev-internal-key-change-in-prod";

          try {
            const res = await fetch(`${backendUrl}/internal/provision-user`, {
              method: "POST",
              headers: {
                "Content-Type": "application/json",
                "X-Internal-Key": internalKey,
              },
              body: JSON.stringify({
                auth_user_id: baUser.id,
                email: baUser.email,
                name: baUser.name,
              }),
            });

            if (!res.ok) {
              const body = await res.text();
              console.error("[auth] provision-user failed", res.status, body);
            }
          } catch (err) {
            // Log but don't throw — auth should still succeed even if provisioning
            // fails (the user can retry or we can re-provision on next login).
            console.error("[auth] provision-user error", err);
          }
        },
      },
    },
  },
});
