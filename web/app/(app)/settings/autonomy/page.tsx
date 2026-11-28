"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { useState } from "react";

import { PageTitle } from "@/components/app-shell";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, Label, LoadingRows, Textarea } from "@/components/ui/primitives";
import { ApiError, api, put } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useAgent, useMe } from "@/lib/hooks";
import { cn } from "@/lib/utils";

interface HistoryItem {
  ts: string;
  actor: string;
  event_type: string;
  from?: string;
  to?: string;
  reason?: string;
  autonomy_level?: string;
}

export default function AutonomyPage() {
  const me = useMe();
  const agent = useAgent();
  const qc = useQueryClient();
  const history = useQuery({ queryKey: ["autonomy-history"], queryFn: () => api<{ items: HistoryItem[] }>("/agent/autonomy/history") });
  const [picked, setLevel] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const level = picked ?? agent.data?.autonomy_level ?? "";

  const isOwner = me.data?.user.role === "ap_owner";
  const save = useMutation({
    mutationFn: () => put("/agent/autonomy", { level, reason }),
    onSuccess: () => {
      setReason("");
      setError(null);
      qc.invalidateQueries({ queryKey: ["agent"] });
      qc.invalidateQueries({ queryKey: ["autonomy-history"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Could not save"),
  });

  if (agent.isLoading) return <LoadingRows />;
  if (agent.error) return <ErrorState error={agent.error} onRetry={() => agent.refetch()} />;
  const a = agent.data!;

  return (
    <div className="max-w-4xl">
      <PageTitle
        title="Autonomy"
        subtitle={`How much ${a.name} may do on its own. The owner (${a.owner.display_name}) sets this and every change is audited.`}
      />
      {!isOwner && (
        <Card className="mb-4 flex items-center gap-2 p-3 text-sm text-muted-foreground">
          <Lock className="h-4 w-4" /> Only the AP owner can change the autonomy level.
        </Card>
      )}
      <div className="grid gap-3" role="radiogroup" aria-label="Autonomy level">
        {a.levels.map((l) => {
          const selected = level === l.level;
          const disabled = !l.enabled || !isOwner;
          return (
            <button
              key={l.level}
              type="button"
              role="radio"
              aria-checked={selected}
              disabled={disabled}
              data-testid={`level-${l.level}`}
              onClick={() => setLevel(l.level)}
              className={cn(
                "flex items-start gap-3 rounded-lg border p-4 text-left transition-colors",
                selected ? "border-primary bg-accent" : "border-border bg-card hover:bg-muted/50",
                !l.enabled && "cursor-not-allowed opacity-60",
              )}
            >
              <span className="font-mono text-sm font-semibold">{l.level}</span>
              <span className="flex-1">
                <span className="flex items-center gap-2 text-sm font-medium">
                  {l.name}
                  {a.autonomy_level === l.level && <Badge tone="primary">Current</Badge>}
                  {!l.enabled && <Badge>Disabled</Badge>}
                </span>
                <span className="mt-0.5 block text-sm text-muted-foreground">{l.description}</span>
              </span>
            </button>
          );
        })}
      </div>
      <p className="mt-3 text-xs text-muted-foreground">
        Critical exceptions (duplicates, bank-detail changes, vendor mismatches, missing PO, unreadable documents and amounts above the hard cap) always wait for the owner, at every level.
      </p>

      {isOwner && (
        <Card className="mt-4 space-y-3 p-4">
          <div className="space-y-1.5">
            <Label htmlFor="reason">Reason for the change (required, audited)</Label>
            <Textarea id="reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Two weeks at L2 with zero overturned decisions" />
          </div>
          {error && (
            <p role="alert" className="text-sm text-critical">
              {error}
            </p>
          )}
          <Button disabled={level === a.autonomy_level || reason.trim().length < 5} loading={save.isPending} onClick={() => save.mutate()}>
            Set autonomy to {level}
          </Button>
        </Card>
      )}

      <Card className="mt-4">
        <CardHeader title="History" />
        {history.isLoading && <LoadingRows rows={3} />}
        {history.data && history.data.items.length === 0 && <EmptyState title="No changes yet" />}
        {history.data && history.data.items.length > 0 && (
          <ul className="divide-y divide-border text-sm">
            {history.data.items.map((h, i) => (
              <li key={i} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2.5">
                <span>
                  {h.event_type === "agent.created" ? (
                    <>Agent created at {h.autonomy_level}</>
                  ) : (
                    <>
                      <span className="font-mono">{h.from}</span> → <span className="font-mono font-semibold">{h.to}</span>
                      <span className="text-muted-foreground"> — “{h.reason}”</span>
                    </>
                  )}
                </span>
                <span className="text-xs text-muted-foreground">
                  {h.actor} · {formatDateTime(h.ts)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
