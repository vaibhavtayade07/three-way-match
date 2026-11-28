"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { ShieldCheck, ShieldX } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { PageTitle } from "@/components/app-shell";
import { Button, Card, EmptyState, ErrorState, Input, LoadingRows, Select, Table, Td, Th } from "@/components/ui/primitives";
import { ApiError, api, qs } from "@/lib/api";
import { formatDateTime, shortId } from "@/lib/format";
import { useMe } from "@/lib/hooks";
import type { AuditItem, Paged } from "@/lib/types";

interface VerifyResult {
  ok: boolean;
  events_checked: number;
  first_break: { id: number; event_type: string; reason: string } | null;
}

export default function AuditPage() {
  const me = useMe();
  const [filters, setFilters] = useState({ case_id: "", actor: "", event_type: "", page: 1 });
  const q = useQuery({
    queryKey: ["audit", filters],
    queryFn: () => api<Paged<AuditItem> & { event_types: string[] }>(`/audit${qs({ ...filters, page_size: 50 })}`),
  });
  const verify = useMutation({ mutationFn: () => api<VerifyResult>("/audit/verify") });
  const canVerify = me.data && ["auditor", "ap_owner"].includes(me.data.user.role);
  const pages = q.data ? Math.max(1, Math.ceil(q.data.total / q.data.page_size)) : 1;

  return (
    <div>
      <PageTitle
        title="Audit log"
        subtitle="Append-only and hash-chained. Every agent step, human action, autonomy change, memory change and posting."
        action={
          canVerify ? (
            <Button variant="outline" loading={verify.isPending} onClick={() => verify.mutate()} data-testid="verify-chain">
              <ShieldCheck className="h-4 w-4" /> Verify chain
            </Button>
          ) : undefined
        }
      />
      {verify.data && (
        <Card className={`mb-3 flex items-center gap-2 p-3 text-sm ${verify.data.ok ? "text-ok" : "text-critical"}`} role="status">
          {verify.data.ok ? <ShieldCheck className="h-4 w-4" /> : <ShieldX className="h-4 w-4" />}
          {verify.data.ok
            ? `Chain intact: ${verify.data.events_checked} events verified.`
            : `Chain broken at event #${verify.data.first_break?.id} (${verify.data.first_break?.reason}).`}
        </Card>
      )}
      {verify.error && <p className="mb-2 text-sm text-critical">{verify.error instanceof ApiError ? verify.error.detail : "Verify failed"}</p>}
      <Card className="mb-3 flex flex-wrap gap-2 p-3">
        <Input aria-label="Case ID" placeholder="Case ID" className="w-72" value={filters.case_id} onChange={(e) => setFilters({ ...filters, case_id: e.target.value.trim(), page: 1 })} />
        <Input aria-label="Actor" placeholder="Actor" className="w-56" value={filters.actor} onChange={(e) => setFilters({ ...filters, actor: e.target.value, page: 1 })} />
        <Select aria-label="Event type" value={filters.event_type} onChange={(e) => setFilters({ ...filters, event_type: e.target.value, page: 1 })}>
          <option value="">All event types</option>
          {q.data?.event_types.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </Select>
      </Card>
      <Card>
        {q.isLoading && <LoadingRows />}
        {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
        {q.data && q.data.items.length === 0 && <EmptyState title="No events" />}
        {q.data && q.data.items.length > 0 && (
          <>
            <Table>
              <thead>
                <tr>
                  <Th>#</Th>
                  <Th>Time</Th>
                  <Th>Event</Th>
                  <Th>Actor</Th>
                  <Th>Case</Th>
                  <Th>Payload</Th>
                  <Th>Hash</Th>
                </tr>
              </thead>
              <tbody>
                {q.data.items.map((e) => (
                  <tr key={e.id}>
                    <Td className="font-mono text-xs">{e.id}</Td>
                    <Td className="text-xs whitespace-nowrap">{formatDateTime(e.ts)}</Td>
                    <Td className="font-mono text-xs">{e.event_type}</Td>
                    <Td className="max-w-48 truncate text-xs">{e.actor}</Td>
                    <Td className="text-xs">
                      {e.case_id ? (
                        <Link className="text-primary hover:underline" href={`/cases/${e.case_id}`}>
                          {shortId(e.case_id)}
                        </Link>
                      ) : (
                        "—"
                      )}
                    </Td>
                    <Td className="max-w-md">
                      <code className="line-clamp-2 font-mono text-[11px] break-all text-muted-foreground">{JSON.stringify(e.payload)}</code>
                    </Td>
                    <Td className="font-mono text-[11px] text-muted-foreground" title={e.hash}>
                      {e.hash.slice(0, 10)}…
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <div className="flex items-center justify-end gap-2 p-3 text-xs text-muted-foreground">
              <Button size="sm" variant="outline" disabled={filters.page <= 1} onClick={() => setFilters({ ...filters, page: filters.page - 1 })}>
                Previous
              </Button>
              Page {filters.page} of {pages}
              <Button size="sm" variant="outline" disabled={filters.page >= pages} onClick={() => setFilters({ ...filters, page: filters.page + 1 })}>
                Next
              </Button>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
