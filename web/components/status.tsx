import { Badge, type Tone } from "@/components/ui/primitives";
import { humanize } from "@/lib/format";

const STATUS_TONE: Record<string, Tone> = {
  received: "neutral",
  extracting: "info",
  matching: "info",
  deciding: "info",
  awaiting_approval: "minor",
  approved: "primary",
  posted: "ok",
  rejected: "major",
  observed: "neutral",
  failed: "critical",
};

export function StatusBadge({ status }: { status: string }) {
  const running = ["received", "extracting", "matching", "deciding", "approved"].includes(status);
  return (
    <Badge tone={STATUS_TONE[status] ?? "neutral"} data-status={status}>
      {running && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" aria-hidden />}
      {status === "awaiting_approval" ? "Awaiting approval" : humanize(status)}
    </Badge>
  );
}

export function SeverityBadge({ severity }: { severity: string | null | undefined }) {
  if (!severity) return <Badge tone="ok">Clean</Badge>;
  return <Badge tone={severity as Tone}>{humanize(severity)}</Badge>;
}

export function DecisionBadge({ decision }: { decision: string | null }) {
  if (!decision) return <span className="text-xs text-muted-foreground">—</span>;
  const tone: Tone =
    decision === "AUTO_APPROVE"
      ? "ok"
      : decision === "APPROVE_WITH_NOTE"
        ? "primary"
        : decision === "REJECT_RECOMMENDED"
          ? "critical"
          : decision === "OBSERVED"
            ? "neutral"
            : "minor";
  return <Badge tone={tone}>{humanize(decision)}</Badge>;
}
