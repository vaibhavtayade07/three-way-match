"use client";

import { useQuery } from "@tanstack/react-query";
import { ShieldAlert } from "lucide-react";
import Link from "next/link";

import { PageTitle } from "@/components/app-shell";
import { DecisionBadge, SeverityBadge } from "@/components/status";
import { Badge, Card, EmptyState, ErrorState, LoadingRows } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { formatDateTime, formatINR, humanize } from "@/lib/format";
import { useMe } from "@/lib/hooks";
import type { CaseSummary, Paged } from "@/lib/types";

export default function InboxPage() {
  const me = useMe();
  const q = useQuery({
    queryKey: ["cases", "inbox"],
    queryFn: () => api<Paged<CaseSummary>>("/cases?status=awaiting_approval&sort=priority&page_size=100"),
    refetchInterval: 5_000,
  });
  const role = me.data?.user.role;

  return (
    <div>
      <PageTitle
        title="Approval inbox"
        subtitle="Cases the agents could not finish on their own, most severe and largest first."
      />
      <Card>
        {q.isLoading && <LoadingRows />}
        {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
        {q.data && q.data.items.length === 0 && (
          <EmptyState title="Nothing waiting" hint="Every case is either posted, rejected or still running." />
        )}
        {q.data && q.data.items.length > 0 && (
          <ul className="divide-y divide-border" data-testid="inbox-list">
            {q.data.items.map((c) => {
              const ownerOnly = c.required_approver_role === "ap_owner";
              return (
                <li key={c.id}>
                  <Link href={`/cases/${c.id}`} className="flex flex-col gap-2 p-4 hover:bg-muted/40 sm:flex-row sm:items-center">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <SeverityBadge severity={c.max_severity} />
                        <span className="font-medium">{c.vendor_name ?? "Unknown vendor"}</span>
                        <span className="font-mono text-xs text-muted-foreground">{c.invoice_number ?? c.filename}</span>
                        {ownerOnly && (
                          <Badge tone={role === "ap_clerk" ? "critical" : "neutral"} title="Only the AP owner can approve this case">
                            <ShieldAlert className="h-3 w-3" aria-hidden /> Owner approval
                          </Badge>
                        )}
                      </div>
                      <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{c.waiting_reason}</p>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {c.blocking_codes.map((code) => (
                          <Badge key={code}>{humanize(code)}</Badge>
                        ))}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-4 sm:flex-col sm:items-end sm:gap-1">
                      <span className="num text-base font-semibold">{formatINR(c.grand_total)}</span>
                      <DecisionBadge decision={c.decision} />
                      <span className="text-xs text-muted-foreground">{formatDateTime(c.created_at)}</span>
                    </div>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </div>
  );
}
