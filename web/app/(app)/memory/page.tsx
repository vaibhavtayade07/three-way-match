"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { PageTitle } from "@/components/app-shell";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, Table, Td, Th, type Tone } from "@/components/ui/primitives";
import { ApiError, api, post } from "@/lib/api";
import { formatDate, humanize, shortId } from "@/lib/format";
import { useMe } from "@/lib/hooks";
import type { MemoryItem } from "@/lib/types";
import { cn } from "@/lib/utils";

const TABS = ["proposed", "active", "revoked", "expired"] as const;
const TONE: Record<string, Tone> = { proposed: "minor", active: "ok", revoked: "neutral", expired: "neutral" };

export default function MemoryPage() {
  const me = useMe();
  const qc = useQueryClient();
  const [tab, setTab] = useState<(typeof TABS)[number]>("proposed");
  const [error, setError] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["memory", tab], queryFn: () => api<{ items: MemoryItem[] }>(`/memory?status=${tab}`) });
  const isOwner = me.data?.user.role === "ap_owner";
  const decide = useMutation({
    mutationFn: ({ id, verb }: { id: number; verb: "accept" | "revoke" }) => post(`/memory/${id}/${verb}`),
    onSuccess: () => {
      setError(null);
      qc.invalidateQueries({ queryKey: ["memory"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Failed"),
  });

  return (
    <div>
      <PageTitle
        title="Governed memory"
        subtitle="What the agent has learned from human corrections. Nothing is used until the owner accepts it; everything expires after 180 days and can never override a hard rule."
      />
      <div className="mb-3 flex gap-1">
        {TABS.map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            className={cn("rounded-lg px-3 py-1.5 text-sm", tab === t ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:bg-muted")}
          >
            {humanize(t)}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className="mb-2 text-sm text-critical">
          {error}
        </p>
      )}
      <Card>
        {q.isLoading && <LoadingRows />}
        {q.error && <ErrorState error={q.error} onRetry={() => q.refetch()} />}
        {q.data && q.data.items.length === 0 && (
          <EmptyState title={`No ${tab} memory`} hint={tab === "proposed" ? "Proposals appear when a reviewer edits a match." : undefined} />
        )}
        {q.data && q.data.items.length > 0 && (
          <Table>
            <thead>
              <tr>
                <Th>#</Th>
                <Th>Kind</Th>
                <Th>Content</Th>
                <Th>Scope</Th>
                <Th>From case</Th>
                <Th>Created by / owner</Th>
                <Th>Expires</Th>
                <Th>Status</Th>
                <Th />
              </tr>
            </thead>
            <tbody>
              {q.data.items.map((m) => (
                <tr key={m.id}>
                  <Td className="font-mono text-xs">#{m.id}</Td>
                  <Td className="text-xs">{humanize(m.kind)}</Td>
                  <Td className="max-w-md font-mono text-xs break-words">{JSON.stringify(m.content)}</Td>
                  <Td className="text-xs">{m.scope}</Td>
                  <Td className="text-xs">
                    {m.created_from_case_id ? (
                      <Link className="text-primary hover:underline" href={`/cases/${m.created_from_case_id}`}>
                        {shortId(m.created_from_case_id)}
                      </Link>
                    ) : (
                      "—"
                    )}
                  </Td>
                  <Td className="text-xs">
                    {m.created_by}
                    <div className="text-muted-foreground">owner {m.owner}</div>
                  </Td>
                  <Td className="text-xs">{formatDate(m.expires_at)}</Td>
                  <Td>
                    <Badge tone={TONE[m.status]}>{humanize(m.status)}</Badge>
                  </Td>
                  <Td className="text-right whitespace-nowrap">
                    {isOwner && m.status === "proposed" && (
                      <Button size="sm" onClick={() => decide.mutate({ id: m.id, verb: "accept" })}>
                        Accept
                      </Button>
                    )}{" "}
                    {isOwner && (m.status === "proposed" || m.status === "active") && (
                      <Button size="sm" variant="outline" onClick={() => decide.mutate({ id: m.id, verb: "revoke" })}>
                        Revoke
                      </Button>
                    )}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
      {!isOwner && <p className="mt-2 text-xs text-muted-foreground">Only the AP owner can accept or revoke memory.</p>}
    </div>
  );
}
