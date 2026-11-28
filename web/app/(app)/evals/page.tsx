"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, XCircle } from "lucide-react";

import { PageTitle } from "@/components/app-shell";
import { Card, CardHeader, EmptyState, ErrorState, LoadingRows, Table, Td, Th } from "@/components/ui/primitives";
import { ApiError, api } from "@/lib/api";
import { humanize } from "@/lib/format";

interface CodeMetric {
  tp: number;
  fp: number;
  fn: number;
  precision: number | null;
  recall: number | null;
  f1: number | null;
  support: number;
}

interface Report {
  header: { date: string; git_sha: string; mode: string; provider: string; model: string; prompt_versions: Record<string, string>; policy_hash: string; policy_version: number; invoices: number };
  extraction: { field_accuracy: Record<string, number>; invoice_exact_match_rate: number };
  exceptions: Record<string, CodeMetric>;
  confusion: Record<string, { detected?: number; missed?: number; false_positive?: number }>;
  decision_accuracy: Record<string, number>;
  false_auto_approval: { count: number; cases_needing_human: number; rate: number };
  critical_recall: number;
  latency_ms: { median: number; p95: number };
  usage: { calls?: number; tokens_in?: number; tokens_out?: number; cost_per_invoice?: number };
}

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`);

function Gate({ label, value, ok, target }: { label: string; value: string; ok: boolean; target: string }) {
  return (
    <Card className="flex items-center gap-3 p-4">
      {ok ? <CheckCircle2 className="h-6 w-6 text-ok" /> : <XCircle className="h-6 w-6 text-critical" />}
      <div>
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className="num text-xl font-semibold">{value}</p>
        <p className="text-xs text-muted-foreground">target {target}</p>
      </div>
    </Card>
  );
}

export default function EvalsPage() {
  const q = useQuery({ queryKey: ["evals"], queryFn: () => api<Report>("/evals/latest"), retry: false });
  if (q.isLoading) return <LoadingRows rows={8} />;
  if (q.error instanceof ApiError && q.error.status === 404)
    return <EmptyState title="No evaluation report yet" hint="Run `make eval` to generate data/eval/latest.json." />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  const r = q.data!;
  const h = r.header;

  return (
    <div>
      <PageTitle
        title="Evaluation"
        subtitle={`${h.invoices} golden invoices · ${h.mode} mode · ${h.provider} / ${h.model} · ${h.date} · git ${h.git_sha} · policy ${h.policy_hash}`}
      />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Gate label="False auto-approval rate" value={pct(r.false_auto_approval.rate)} ok={r.false_auto_approval.count === 0} target="0" />
        <Gate label="Critical-exception recall" value={pct(r.critical_recall)} ok={r.critical_recall >= 1} target="100%" />
        <Gate label="Invoice-level exact extraction" value={pct(r.extraction.invoice_exact_match_rate)} ok={r.extraction.invoice_exact_match_rate >= 0.9} target="≥ 90%" />
        <Card className="p-4">
          <p className="text-xs text-muted-foreground">Latency (median / p95)</p>
          <p className="num text-xl font-semibold">
            {r.latency_ms.median.toFixed(0)} / {r.latency_ms.p95.toFixed(0)} ms
          </p>
          <p className="text-xs text-muted-foreground">
            {r.usage.calls ? `${r.usage.calls} LLM calls · $${(r.usage.cost_per_invoice ?? 0).toFixed(4)}/invoice` : "no LLM calls"}
          </p>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="Exception detection" subtitle="Per code: support, precision, recall, F1 and confusion" />
          <Table>
            <thead>
              <tr>
                <Th>Code</Th>
                <Th className="text-right">Support</Th>
                <Th className="text-right">Detected</Th>
                <Th className="text-right">Missed</Th>
                <Th className="text-right">False +</Th>
                <Th className="text-right">Precision</Th>
                <Th className="text-right">Recall</Th>
                <Th className="text-right">F1</Th>
              </tr>
            </thead>
            <tbody className="num">
              {Object.entries(r.exceptions).map(([code, m]) => (
                <tr key={code} className={m.support === 0 && m.fp === 0 ? "text-muted-foreground" : ""}>
                  <Td className="font-sans">{humanize(code)}</Td>
                  <Td className="text-right">{m.support}</Td>
                  <Td className="text-right">{m.tp}</Td>
                  <Td className={`text-right ${m.fn ? "text-critical" : ""}`}>{m.fn}</Td>
                  <Td className={`text-right ${m.fp ? "text-major" : ""}`}>{m.fp}</Td>
                  <Td className="text-right">{pct(m.precision)}</Td>
                  <Td className="text-right">{pct(m.recall)}</Td>
                  <Td className="text-right">{pct(m.f1)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Decision accuracy" subtitle="Outcome and auto-execution per autonomy level" />
            <Table>
              <tbody>
                {Object.entries(r.decision_accuracy).map(([lvl, acc]) => (
                  <tr key={lvl}>
                    <Td className="font-mono">{lvl}</Td>
                    <Td className="num text-right">{pct(acc)}</Td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </Card>
          <Card>
            <CardHeader title="Extraction accuracy" subtitle="Field-level" />
            <div className="max-h-80 overflow-auto">
              <Table>
                <tbody>
                  {Object.entries(r.extraction.field_accuracy).map(([f, acc]) => (
                    <tr key={f}>
                      <Td className="font-mono text-xs">{f}</Td>
                      <Td className="num text-right text-xs">{pct(acc)}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </div>
          </Card>
          <Card className="p-4 text-xs text-muted-foreground">
            Prompt versions:{" "}
            {Object.entries(h.prompt_versions)
              .map(([k, v]) => `${k}@${v}`)
              .join(", ") || "—"}
          </Card>
        </div>
      </div>
    </div>
  );
}
