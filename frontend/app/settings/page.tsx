import { redirect } from "next/navigation";

/**
 * /settings has no index UI — the only settings surface is connectors.
 * Redirect so a bare /settings link never 404s.
 */
export default function SettingsPage() {
  redirect("/settings/connectors");
}
