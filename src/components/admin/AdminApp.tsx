"use client";
import { Activity, AlertTriangle, Boxes, Gauge, Rocket, Route, Server, TrendingUp, Users } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { LogoMark } from "@/components/brand/Logo";
import { Robot } from "@/components/robot/Robot";
import { BRAND } from "@/lib/brand";
import { cn } from "@/lib/format";
import { useSession } from "@/lib/session";
import { BusinessTab } from "./BusinessTab";
import { ErrorsTab } from "./ErrorsTab";
import { LaunchTab } from "./LaunchTab";
import { ModelsTab } from "./ModelsTab";
import { OverviewTab } from "./OverviewTab";
import { ProvidersTab } from "./ProvidersTab";
import { RoutingTab } from "./RoutingTab";
import { UsersTab } from "./UsersTab";

const TABS = [
  { id: "overview", label: "Overview", icon: Gauge, view: OverviewTab },
  { id: "business", label: "Business", icon: TrendingUp, view: BusinessTab },
  { id: "providers", label: "Providers", icon: Server, view: ProvidersTab },
  { id: "models", label: "Models", icon: Boxes, view: ModelsTab },
  { id: "routing", label: "Routing", icon: Route, view: RoutingTab },
  { id: "users", label: "Users", icon: Users, view: UsersTab },
  { id: "errors", label: "Errors", icon: AlertTriangle, view: ErrorsTab },
  { id: "launch", label: "Launch", icon: Rocket, view: LaunchTab },
] as const;

type TabId = (typeof TABS)[number]["id"];

function tabFromHash(): TabId {
  const hash = window.location.hash.slice(1);
  return (TABS.find((t) => t.id === hash)?.id ?? "overview") as TabId;
}

export function AdminApp() {
  const { user, loaded } = useSession();
  const [tab, setTab] = useState<TabId>("overview");

  useEffect(() => {
    setTab(tabFromHash());
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (!loaded) {
    return (
      <div className="mx-auto max-w-7xl space-y-4 px-4 py-10" aria-busy="true">
        <div className="skeleton h-10 w-64 rounded-xl" />
        <div className="skeleton h-64 rounded-xl" />
      </div>
    );
  }

  if (!user?.is_admin) {
    const signedIn = user && !user.is_guest;
    return (
      <main className="flex min-h-dvh flex-col items-center justify-center px-5 text-center">
        <Robot state="think" size={96} />
        <h1 className="mt-6 font-display text-3xl font-semibold text-white">Admins only</h1>
        <p className="mt-2 max-w-md text-white/55">
          {signedIn ? "Your account doesn't have access to this page." : "Your session ended. Log in again to continue."}
        </p>
        <div className="mt-6 flex gap-3">
          {!signedIn && (
            <Link href="/login?next=/admin" className="bg-brand rounded-lg px-5 py-2.5 text-sm font-medium text-ink-950">
              Log in
            </Link>
          )}
          <Link href="/chat" className="rounded-lg border border-white/15 px-5 py-2.5 text-sm text-white/85">
            Open the app
          </Link>
        </div>
      </main>
    );
  }

  const View = TABS.find((t) => t.id === tab)?.view ?? OverviewTab;
  return (
    <div className="min-h-dvh">
      <header className="sticky top-0 z-30 border-b border-white/[0.06] bg-ink-950/85 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center gap-3 px-4 py-3">
          <Link href="/" className="flex items-center gap-2" aria-label={`${BRAND} home`}>
            <LogoMark className="size-7" />
            <span className="hidden font-display font-semibold text-white sm:inline">{BRAND}</span>
          </Link>
          <span className="rounded-md border border-accent/30 px-2 py-0.5 text-xs font-medium text-accent">Admin</span>
          <nav aria-label="Admin sections" className="scrollbar-thin ml-2 flex flex-1 gap-1 overflow-x-auto">
            {TABS.map((t) => (
              <a
                key={t.id}
                href={`#${t.id}`}
                aria-current={tab === t.id ? "page" : undefined}
                className={cn(
                  "flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm transition",
                  tab === t.id ? "bg-white/[0.08] text-white" : "text-white/55 hover:text-white",
                )}
              >
                <t.icon className="size-4" />
                {t.label}
              </a>
            ))}
          </nav>
          <Link href="/status" className="hidden items-center gap-1.5 text-sm text-white/55 hover:text-white md:flex">
            <Activity className="size-4" /> Status
          </Link>
          <Link href="/chat" className="rounded-lg border border-white/12 px-3 py-1.5 text-sm text-white/75 hover:text-white">
            Open app
          </Link>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-7xl px-4 py-6">
        <View />
      </main>
    </div>
  );
}
