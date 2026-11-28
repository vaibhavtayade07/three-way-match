"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  Bot,
  Brain,
  FileUp,
  FlaskConical,
  Gauge,
  Inbox,
  List,
  LogOut,
  Moon,
  ScrollText,
  SlidersHorizontal,
  Sun,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";

import { Badge, Button, Skeleton } from "@/components/ui/primitives";
import { ApiError, post } from "@/lib/api";
import { useAgent, useMe } from "@/lib/hooks";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Dashboard", icon: Gauge },
  { href: "/inbox", label: "Approval inbox", icon: Inbox },
  { href: "/upload", label: "Upload invoices", icon: FileUp },
  { href: "/cases", label: "All cases", icon: List },
  { href: "/memory", label: "Memory", icon: Brain },
  { href: "/audit", label: "Audit log", icon: ScrollText },
  { href: "/evals", label: "Evaluation", icon: FlaskConical },
  { href: "/settings/autonomy", label: "Autonomy", icon: SlidersHorizontal },
];

const ROLE_LABEL: Record<string, string> = { ap_clerk: "AP clerk", ap_owner: "AP owner", auditor: "Auditor" };

function ThemeToggle() {
  const dark = useSyncExternalStore(
    (notify) => {
      const mo = new MutationObserver(notify);
      mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
      return () => mo.disconnect();
    },
    () => document.documentElement.classList.contains("dark"),
    () => false,
  );
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      onClick={() => {
        const next = !dark;
        document.documentElement.classList.toggle("dark", next);
        try {
          localStorage.setItem("theme", next ? "dark" : "light");
        } catch {
          /* storage unavailable */
        }
      }}
    >
      {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </Button>
  );
}

function AgentCard() {
  const agent = useAgent();
  if (agent.isLoading) return <Skeleton className="h-9 w-64" />;
  if (!agent.data) return null;
  const a = agent.data;
  return (
    <div className="flex min-w-0 items-center gap-3" data-testid="agent-card">
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent text-accent-foreground">
        <Bot className="h-5 w-5" aria-hidden />
      </div>
      <div className="min-w-0 leading-tight">
        <div className="flex items-center gap-2">
          <span className="truncate text-sm font-semibold">{a.name}</span>
          <Badge tone="primary" title={a.levels.find((l) => l.level === a.autonomy_level)?.description}>
            {a.autonomy_level} · {a.levels.find((l) => l.level === a.autonomy_level)?.name}
          </Badge>
        </div>
        <p className="truncate text-xs text-muted-foreground">
          {a.agent_id} · owner {a.owner.display_name ?? a.owner.email}
        </p>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const qc = useQueryClient();
  const me = useMe();

  useEffect(() => {
    if (me.error instanceof ApiError && me.error.status === 401) router.replace("/login");
  }, [me.error, router]);

  if (me.isLoading || !me.data) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Skeleton className="h-10 w-48" />
      </div>
    );
  }
  const user = me.data.user;

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-14 shrink-0 flex-col border-r border-border bg-card md:flex 2xl:w-56">
        <div className="flex h-14 items-center gap-2 border-b border-border px-4">
          <span className="inline-block h-3 w-3 rounded-full bg-primary" aria-hidden />
          <span className="hidden text-sm font-semibold tracking-tight 2xl:inline">Three-Way Match</span>
        </div>
        <nav className="flex-1 space-y-0.5 p-2" aria-label="Main">
          {NAV.map(({ href, label, icon: Icon }) => {
            const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                title={label}
                aria-label={label}
                className={cn(
                  "flex items-center justify-center gap-2.5 rounded-lg px-3 py-2 text-sm 2xl:justify-start",
                  active ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:bg-muted",
                )}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden />
                <span className="hidden 2xl:inline">{label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="hidden border-t border-border p-3 text-xs text-muted-foreground 2xl:block">
          Mock ERP · synthetic data
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-border bg-card/95 px-4 backdrop-blur">
          <AgentCard />
          <div className="flex items-center gap-2">
            <div className="hidden text-right leading-tight sm:block">
              <div className="text-sm font-medium" data-testid="current-user">
                {user.display_name}
              </div>
              <div className="text-xs text-muted-foreground">{ROLE_LABEL[user.role] ?? user.role}</div>
            </div>
            <ThemeToggle />
            <Button
              variant="ghost"
              size="icon"
              aria-label="Sign out"
              onClick={async () => {
                await post("/auth/logout");
                qc.clear();
                router.replace("/login");
              }}
            >
              <LogOut className="h-4 w-4" />
            </Button>
          </div>
        </header>
        <nav className="flex gap-1 overflow-x-auto border-b border-border bg-card px-2 py-1.5 md:hidden" aria-label="Main mobile">
          {NAV.map(({ href, label }) => (
            <Link
              key={href}
              href={href}
              className={cn(
                "rounded-md px-2.5 py-1 text-xs whitespace-nowrap",
                (href === "/" ? pathname === "/" : pathname.startsWith(href)) ? "bg-accent font-medium" : "text-muted-foreground",
              )}
            >
              {label}
            </Link>
          ))}
        </nav>
        <main className="min-w-0 flex-1 p-4 lg:p-6">{children}</main>
      </div>
    </div>
  );
}

export function PageTitle({ title, subtitle, action }: { title: string; subtitle?: string; action?: React.ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted-foreground">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}
