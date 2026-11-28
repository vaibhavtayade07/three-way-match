"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Brain, Copy, FileText } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ActionBar } from "@/components/case/actions";
import { MatchTable } from "@/components/case/match-table";
import { AgentTimeline } from "@/components/case/timeline";
import { DecisionBadge, SeverityBadge, StatusBadge } from "@/components/status";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, LoadingRows, Skeleton, Textarea, type Tone } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { formatDate, formatINR, humanize } from "@/lib/format";
import type { CaseDetail } from "@/lib/types";

const PdfViewer = dynamic(() => import("@/components/case/pdf-viewer"), {
  ssr: false,
  loading: () => <Skeleton className="h-[480px] w-full" />,
});

const RUNNING = ["received", "extracting", "matching", "deciding", "approved"];

function EmailDraft({ draft }: { draft: string }) {
  const [text, setText] = useState(draft);
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-2">
      <Textarea rows={10} value={text} onChange={(e) => setText(e.target.value)} aria-label="Vendor email draft" className="font-mono text-xs" />
      <div className="flex items-center justify-between">
        <p className="text-[11px] text-muted-foreground">Draft only. Never sent automatically.</p>
        <Button
          size="sm"
          variant="outline"
          onClick={async () => {
            await navigator.clipboard.writeText(text);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
        >
          <Copy className="h-3.5 w-3.5" /> {copied ? "Copied" : "Copy"}
        </Button>
      </div>
    </div>
  );
}

export default function CasePage() {
  const { id } = useParams<{ id: string }>();
  const q = useQuery({
    queryKey: ["case", id],
    queryFn: () => api<CaseDetail>(`/cases/${id}`),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (!status || RUNNING.includes(status)) return 1500;
      return status === "awaiting_approval" ? 2500 : false;
    },
  });

  if (q.isLoading) return <LoadingRows rows={8} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const c = q.data;
  if (!c) return null;
  const exceptions = c.match?.exceptions ?? [];
  const explanation = (code: string, line: number | null) =>
    c.writeup?.explanations.find((e) => e.code === code && (e.line_no || "") === (line === null ? "" : String(line)))?.text;

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href="/inbox" className="mb-1 inline-flex items-center gap-1 text-xs text-muted-foreground hover:underline">
            <ArrowLeft className="h-3 w-3" /> Inbox
          </Link>
          <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold tracking-tight">
            {c.vendor?.legal_name ?? "Unknown vendor"}
            <span className="font-mono text-base font-normal text-muted-foreground">{c.invoice_number ?? c.file.filename}</span>
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <StatusBadge status={c.status} />
            <DecisionBadge decision={c.decision} />
            <SeverityBadge severity={c.max_severity} />
            <span>Invoice date {formatDate(c.invoice_date)}</span>
            <span>· run at {c.autonomy_level}</span>
            {c.vendor && <span className="font-mono">· {c.vendor.gstin}</span>}
            <span title={c.policy_version_hash}>· policy {c.policy_version_hash.slice(0, 8)}</span>
            {c.duplicate_file && <Badge tone="minor">Same file uploaded before</Badge>}
          </div>
        </div>
        <div className="text-right">
          <p className="text-xs text-muted-foreground">Grand total</p>
          <p className="num text-2xl font-semibold">{formatINR(c.grand_total)}</p>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-[280px_minmax(0,1fr)_330px] 2xl:grid-cols-[minmax(0,9fr)_minmax(0,11fr)_minmax(0,7fr)]">
        {/* Left: document */}
        <Card className="min-w-0 self-start">
          <CardHeader
            title="Invoice"
            subtitle={c.file.filename ?? undefined}
            action={
              <a href={c.file.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
                <FileText className="h-3.5 w-3.5" /> Open full size
              </a>
            }
          />
          <div className="p-3">
            <PdfViewer url={c.file.url} boxes={c.boxes ?? {}} />
          </div>
        </Card>

        {/* Centre: match */}
        <div className="min-w-0 space-y-4">
          <Card>
            <CardHeader
              title="Three-way match"
              subtitle={c.match?.po_numbers.length ? `Against ${c.match.po_numbers.join(", ")}` : "No purchase order matched"}
            />
            {RUNNING.includes(c.status) && !c.match ? (
              <LoadingRows rows={3} />
            ) : c.match && c.match.line_matches.length ? (
              <MatchTable lines={c.match.line_matches} exceptions={exceptions} />
            ) : (
              <EmptyState title="No lines to match" hint={c.error ?? undefined} />
            )}
          </Card>

          <Card>
            <CardHeader title={`Exceptions (${exceptions.length})`} subtitle="Detected by deterministic rules; explained by the Writer" />
            {exceptions.length === 0 ? (
              <EmptyState title="No exceptions" hint="Price, quantity, GST and identity all check out." />
            ) : (
              <ul className="divide-y divide-border" data-testid="exception-list">
                {exceptions.map((e, i) => (
                  <li key={`${e.code}-${i}`} className="p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={e.severity as Tone}>{humanize(e.severity)}</Badge>
                      <span className="text-sm font-medium">{humanize(e.code)}</span>
                      {e.line_no !== null && <span className="text-xs text-muted-foreground">line {e.line_no}</span>}
                    </div>
                    <p className="mt-1 text-sm">{explanation(e.code, e.line_no) ?? e.message}</p>
                    {explanation(e.code, e.line_no) && !explanation(e.code, e.line_no)?.includes(e.message) && (
                      <p className="mt-1 text-xs text-muted-foreground">{e.message}</p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Card>

          {c.writeup && (
            <Card>
              <CardHeader title="Case summary" subtitle={`Writer · ${c.writeup.generated_by}`} />
              <p className="p-4 text-sm leading-relaxed whitespace-pre-line">{c.writeup.summary}</p>
            </Card>
          )}
        </div>

        {/* Right: agents, decision, actions */}
        <div className="min-w-0 space-y-4">
          <Card>
            <CardHeader title="Decision" />
            <div className="space-y-3 p-4">
              {c.decision_detail ? (
                <>
                  <div className="flex items-center justify-between">
                    <DecisionBadge decision={c.decision_detail.outcome} />
                    <span className="text-xs text-muted-foreground">
                      {c.decision_detail.auto_execute ? "Auto-executed" : "Needs a human"}
                    </span>
                  </div>
                  <p className="text-sm">{c.decision_detail.reason}</p>
                  <p className="font-mono text-[11px] text-muted-foreground">
                    rule {c.decision_detail.rule} · policy v{c.decision_detail.policy_version}
                  </p>
                </>
              ) : (
                <p className="text-sm text-muted-foreground">{RUNNING.includes(c.status) ? "Deciding…" : c.error ?? "No decision (document unreadable)."}</p>
              )}
              {c.execution && (
                <div className="rounded-md bg-muted p-2 text-xs">
                  {c.execution.posted || c.execution.already_posted ? (
                    <>
                      {c.execution.already_posted ? "Already posted (idempotency key matched)" : "Posted to AP ledger"} · payment{" "}
                      {c.execution.payment_status} · due {formatDate(c.execution.due_date)}
                    </>
                  ) : (
                    <span className="text-critical">Blocked by Executor re-check: {c.execution.blocked_reason}</span>
                  )}
                </div>
              )}
              {c.status === "awaiting_approval" && <ActionBar c={c} />}
            </div>
          </Card>

          <Card>
            <CardHeader title="Agent timeline" subtitle="Click a step for inputs/outputs, duration and model" />
            <div className="p-4">
              <AgentTimeline events={c.timeline} />
            </div>
          </Card>

          <Card>
            <CardHeader title="Memory" action={<Brain className="h-4 w-4 text-muted-foreground" />} />
            <div className="space-y-2 p-4 text-xs">
              {c.applied_memory.length === 0 && c.proposed_memory.length === 0 && (
                <p className="text-muted-foreground">No memory applied to this case.</p>
              )}
              {c.applied_memory.map((m) => (
                <div key={m.id} data-testid="applied-memory">
                  <Badge tone="primary">Applied memory #{m.id}</Badge>{" "}
                  <span className="text-muted-foreground">{humanize(m.kind)}:</span> {JSON.stringify(m.content)}
                </div>
              ))}
              {c.proposed_memory.map((m) => (
                <div key={m.id}>
                  <Badge>Proposed #{m.id} · {m.status}</Badge> <span className="text-muted-foreground">{humanize(m.kind)}</span>{" "}
                  <Link href="/memory" className="text-primary hover:underline">
                    review
                  </Link>
                </div>
              ))}
            </div>
          </Card>

          {c.writeup?.email_draft && (
            <Card>
              <CardHeader title="Vendor email draft" />
              <div className="p-4">
                <EmailDraft key={c.writeup.email_draft} draft={c.writeup.email_draft} />
              </div>
            </Card>
          )}

          {c.human_actions.length > 0 && (
            <Card>
              <CardHeader title="Human actions" />
              <ul className="space-y-2 p-4 text-xs">
                {c.human_actions.map((a, i) => (
                  <li key={i}>
                    <span className="font-medium">{humanize(a.action)}</span> by {a.user}
                    {a.comment && <span className="text-muted-foreground">: “{a.comment}”</span>}
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <p className="text-[11px] text-muted-foreground">
            LLM usage: {c.llm_usage.calls} call(s), {c.llm_usage.tokens_in}/{c.llm_usage.tokens_out} tokens, est. ${c.llm_usage.cost_estimate}
          </p>
        </div>
      </div>
    </div>
  );
}
