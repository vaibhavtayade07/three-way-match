"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { PageTitle } from "@/components/app-shell";
import { Card, CardHeader, EmptyState, ErrorState, LoadingRows, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { formatDuration, formatINR, humanize } from "@/lib/format";
import { useAgent } from "@/lib/hooks";
import type { Metrics } from "@/lib/types";

function Kpi({ label, value, hint, href }: { label: string; value: React.ReactNode; hint?: string; href?: string }) {
  const body = (
    <Card className="h-full p-4 transition-colors hover:bg-muted/40">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="num mt-1 text-2xl font-semibold tracking-tight">{value}</p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </Card>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

const SEV_COLORS: Record<string, string> = {
  critical: "var(--critical)",
  major: "var(--major)",
  minor: "var(--minor)",
  info: "var(--info)",
};

export default function DashboardPage() {
  const metrics = useQuery({
    queryKey: ["metrics"],
    queryFn: () => api<Metrics>("/metrics/summary"),
    refetchInterval: 10_000,
  });
  const agent = useAgent();

  return (
    <div>
      <PageTitle title="Dashboard" subtitle="What the agents did, what is waiting for a human, and how much money is on hold." />
      {metrics.isLoading && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      )}
      {metrics.error && <ErrorState error={metrics.error} onRetry={() => metrics.refetch()} />}
      {metrics.data && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Kpi label="Cases today" value={metrics.data.cases_today} hint={`${metrics.data.cases_total} in total`} href="/cases" />
            <Kpi
              label="Auto-posted"
              value={metrics.data.auto_posted_pct === null ? "—" : `${metrics.data.auto_posted_pct}%`}
              hint={`${metrics.data.auto_posted} of ${metrics.data.posted} posted, no human needed`}
            />
            <Kpi label="Awaiting approval" value={metrics.data.awaiting_approval} hint="Open the inbox" href="/inbox" />
            <Kpi label="Value on hold" value={formatINR(metrics.data.value_on_hold)} hint="Invoices awaiting a decision" />
            <Kpi
              label="Median time to decision"
              value={formatDuration(metrics.data.median_seconds_to_decision)}
              hint="Upload → policy decision, last 30 days"
            />
          </div>

          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader title="Exceptions by type" subtitle="All cases, stacked by severity" />
              {metrics.data.exceptions_by_type.length === 0 ? (
                <EmptyState title="No exceptions yet" hint="Upload invoices to see what the Matcher finds." />
              ) : (
                <div className="h-72 p-3">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={metrics.data.exceptions_by_type.map((e) => ({ ...e, name: humanize(e.code) }))}
                      layout="vertical"
                      margin={{ left: 40, right: 16 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
                      <XAxis type="number" allowDecimals={false} stroke="var(--muted-foreground)" fontSize={11} />
                      <YAxis type="category" dataKey="name" width={150} stroke="var(--muted-foreground)" fontSize={11} />
                      <Tooltip
                        contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }}
                        cursor={{ fill: "var(--muted)" }}
                      />
                      {(["critical", "major", "minor", "info"] as const).map((sev) => (
                        <Bar key={sev} dataKey={sev} stackId="s" fill={SEV_COLORS[sev]} name={humanize(sev)} />
                      ))}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>

            <Card>
              <CardHeader title="Agent" subtitle="Identity, owner and current autonomy" />
              {agent.isLoading ? (
                <LoadingRows rows={3} />
              ) : agent.data ? (
                <div className="space-y-3 p-4 text-sm">
                  <div>
                    <p className="text-lg font-semibold">{agent.data.name}</p>
                    <p className="font-mono text-xs text-muted-foreground">{agent.data.agent_id}</p>
                  </div>
                  <p className="text-muted-foreground">{agent.data.description}</p>
                  <dl className="grid grid-cols-2 gap-2 text-xs">
                    <dt className="text-muted-foreground">Owner</dt>
                    <dd>{agent.data.owner.display_name} ({agent.data.owner.email})</dd>
                    <dt className="text-muted-foreground">Autonomy</dt>
                    <dd>
                      {agent.data.autonomy_level} ·{" "}
                      {agent.data.levels.find((l) => l.level === agent.data.autonomy_level)?.name}
                    </dd>
                  </dl>
                  <Link href="/settings/autonomy" className="text-xs text-primary hover:underline">
                    Change autonomy →
                  </Link>
                </div>
              ) : null}
            </Card>
          </div>

          <Card className="mt-4">
            <CardHeader title="Cases by status" />
            <div className="flex flex-wrap gap-6 p-4 text-sm">
              {Object.entries(metrics.data.by_status).length === 0 && (
                <span className="text-muted-foreground">No cases yet.</span>
              )}
              {Object.entries(metrics.data.by_status).map(([status, count]) => (
                <Link key={status} href={`/cases?status=${status}`} className="hover:underline">
                  <span className="num text-lg font-semibold">{count}</span>{" "}
                  <span className="text-muted-foreground">{humanize(status)}</span>
                </Link>
              ))}
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
