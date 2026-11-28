"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { PageTitle } from "@/components/app-shell";
import { DecisionBadge, SeverityBadge, StatusBadge } from "@/components/status";
import { Button, Card, EmptyState, ErrorState, Input, LoadingRows, Select, Table, Td, Th } from "@/components/ui/primitives";
import { api, qs } from "@/lib/api";
import { formatDateTime, formatINR } from "@/lib/format";
import type { CaseSummary, Paged } from "@/lib/types";

const STATUSES = ["received", "extracting", "matching", "deciding", "awaiting_approval", "approved", "posted", "rejected", "observed", "failed"];
const SEVERITIES = ["critical", "major", "minor", "info"];

function CasesTable() {
  const router = useRouter();
  const params = useSearchParams();
  const filters = {
    status: params.get("status") ?? "",
    severity: params.get("severity") ?? "",
    q: params.get("q") ?? "",
    date_from: params.get("date_from") ?? "",
    date_to: params.get("date_to") ?? "",
    page: Number(params.get("page") ?? "1"),
  };
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params.toString());
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "page") next.delete("page");
    router.replace(`/cases?${next.toString()}`);
  };
  const query = useQuery({
    queryKey: ["cases", filters],
    queryFn: () => api<Paged<CaseSummary>>(`/cases${qs({ ...filters, page_size: 25 })}`),
    refetchInterval: 8_000,
  });
  const pages = query.data ? Math.max(1, Math.ceil(query.data.total / query.data.page_size)) : 1;

  return (
    <div>
      <PageTitle title="All cases" subtitle="Every invoice the agents have processed." />
      <Card className="mb-3 flex flex-wrap items-end gap-2 p-3">
        <Select aria-label="Status" value={filters.status} onChange={(e) => set("status", e.target.value)}>
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>
              {s.replace("_", " ")}
            </option>
          ))}
        </Select>
        <Select aria-label="Severity" value={filters.severity} onChange={(e) => set("severity", e.target.value)}>
          <option value="">Any severity</option>
          {SEVERITIES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
        <Input aria-label="From date" type="date" className="w-40" value={filters.date_from} onChange={(e) => set("date_from", e.target.value)} />
        <Input aria-label="To date" type="date" className="w-40" value={filters.date_to} onChange={(e) => set("date_to", e.target.value)} />
        <Input
          aria-label="Invoice number"
          placeholder="Invoice number…"
          className="w-48"
          defaultValue={filters.q}
          onKeyDown={(e) => e.key === "Enter" && set("q", (e.target as HTMLInputElement).value)}
        />
        {(filters.status || filters.severity || filters.q || filters.date_from || filters.date_to) && (
          <Button variant="ghost" size="sm" onClick={() => router.replace("/cases")}>
            Clear
          </Button>
        )}
      </Card>
      <Card>
        {query.isLoading && <LoadingRows />}
        {query.error && <ErrorState error={query.error} onRetry={() => query.refetch()} />}
        {query.data && query.data.items.length === 0 && <EmptyState title="No cases match" />}
        {query.data && query.data.items.length > 0 && (
          <>
            <Table>
              <thead>
                <tr>
                  <Th>Created</Th>
                  <Th>Vendor</Th>
                  <Th>Invoice</Th>
                  <Th className="text-right">Amount</Th>
                  <Th>Severity</Th>
                  <Th>Decision</Th>
                  <Th>Status</Th>
                  <Th>Level</Th>
                </tr>
              </thead>
              <tbody>
                {query.data.items.map((c) => (
                  <tr key={c.id} className="cursor-pointer hover:bg-muted/40" onClick={() => router.push(`/cases/${c.id}`)}>
                    <Td className="text-xs whitespace-nowrap text-muted-foreground">{formatDateTime(c.created_at)}</Td>
                    <Td className="max-w-56 truncate">
                      <Link href={`/cases/${c.id}`} className="hover:underline" onClick={(e) => e.stopPropagation()}>
                        {c.vendor_name ?? "—"}
                      </Link>
                    </Td>
                    <Td className="font-mono text-xs">{c.invoice_number ?? c.filename}</Td>
                    <Td className="num text-right">{formatINR(c.grand_total)}</Td>
                    <Td>
                      <SeverityBadge severity={c.max_severity} />
                    </Td>
                    <Td>
                      <DecisionBadge decision={c.decision} />
                    </Td>
                    <Td>
                      <StatusBadge status={c.status} />
                    </Td>
                    <Td className="text-xs">{c.autonomy_level}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <div className="flex items-center justify-between p-3 text-xs text-muted-foreground">
              <span>
                {query.data.total} case{query.data.total === 1 ? "" : "s"}
              </span>
              <div className="flex items-center gap-2">
                <Button size="sm" variant="outline" disabled={filters.page <= 1} onClick={() => set("page", String(filters.page - 1))}>
                  Previous
                </Button>
                <span>
                  Page {filters.page} of {pages}
                </span>
                <Button size="sm" variant="outline" disabled={filters.page >= pages} onClick={() => set("page", String(filters.page + 1))}>
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}

export default function CasesPage() {
  return (
    <Suspense fallback={<LoadingRows />}>
      <CasesTable />
    </Suspense>
  );
}
