import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { AdminApp } from "@/components/admin/AdminApp";
import { isAdminSession } from "@/lib/server/engine";

export const dynamic = "force-dynamic";

/** Even the tab title gives nothing away: for anyone but an admin it's the same as any unknown address. */
export async function generateMetadata(): Promise<Metadata> {
  return (await isAdminSession()) ? { title: "Admin", robots: { index: false, follow: false } } : {};
}

/**
 * Checked on the server before anything is sent: anyone who isn't a signed-in admin gets the ordinary
 * "page not found", so typing /admin reveals nothing, not even that the page exists. The numbers inside
 * come from /admin/* engine routes, which check the account again on every request.
 */
export default async function AdminPage() {
  if (!(await isAdminSession())) notFound();
  return <AdminApp />;
}
