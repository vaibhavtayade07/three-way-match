"use client";

import { CheckCircle2, ChevronRight, Circle, CircleDashed, XCircle } from "lucide-react";
import { useState } from "react";

import { formatDateTime, humanize } from "@/lib/format";
import type { TimelineEvent } from "@/lib/types";

const AGENTS = [
  { node: "intake", label: "Intake", role: "D · reads the document" },
  { node: "matcher", label: "Matcher", role: "A · three-way match" },
  { node: "policy", label: "Policy", role: "A · applies AP policy" },
  { node: "writer", label: "Writer", role: "O · explains and drafts" },
  { node: "executor", label: "Executor", role: "X · re-checks and posts" },
];

function Step({ label, role, done, failed, events }: { label: string; role: string; done: TimelineEvent[]; failed: boolean; events: TimelineEvent[] }) {
  const [open, setOpen] = useState(false);
  const last = done[done.length - 1];
  const running = !last && events.length > 0 && !failed;
  const payload = last?.payload as { duration_ms?: number; model?: string | null; llm_calls?: number; summary?: Record<string, unknown> } | undefined;
  return (
    <li className="relative pl-7">
      <span className="absolute top-0.5 left-0">
        {failed ? (
          <XCircle className="h-5 w-5 text-critical" />
        ) : last ? (
          <CheckCircle2 className="h-5 w-5 text-ok" />
        ) : running ? (
          <CircleDashed className="h-5 w-5 animate-spin text-info" />
        ) : (
          <Circle className="h-5 w-5 text-border" />
        )}
      </span>
      <button type="button" className="flex w-full items-center justify-between gap-2 text-left" onClick={() => setOpen(!open)} disabled={!last}>
        <span>
          <span className="text-sm font-medium">{label}</span>
          <span className="block text-[11px] text-muted-foreground">{role}</span>
        </span>
        {last && (
          <span className="flex items-center gap-1 text-xs text-muted-foreground">
            {payload?.duration_ms !== undefined && `${payload.duration_ms} ms`}
            <ChevronRight className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-90" : ""}`} />
          </span>
        )}
      </button>
      {open && payload && (
        <div className="mt-1.5 rounded-md bg-muted p-2 text-[11px]">
          <div className="mb-1 text-muted-foreground">
            {done.length > 1 && `${done.length} runs · `}model: {payload.model ?? "none (deterministic)"}
            {payload.llm_calls ? ` · ${payload.llm_calls} LLM call(s)` : ""}
          </div>
          <pre className="font-mono break-words whitespace-pre-wrap">{JSON.stringify(payload.summary ?? {}, null, 2)}</pre>
        </div>
      )}
    </li>
  );
}

export function AgentTimeline({ events }: { events: TimelineEvent[] }) {
  const other = events.filter((e) => !e.event_type.startsWith("agent.step."));
  return (
    <div>
      <ol className="space-y-3" data-testid="agent-timeline">
        {AGENTS.map((a) => {
          const mine = events.filter((e) => e.event_type.startsWith("agent.step.") && e.payload.node === a.node);
          return (
            <Step
              key={a.node}
              label={a.label}
              role={a.role}
              events={mine}
              done={mine.filter((e) => e.event_type === "agent.step.completed")}
              failed={mine.some((e) => e.event_type === "agent.step.failed")}
            />
          );
        })}
      </ol>
      {other.length > 0 && (
        <details className="mt-3 text-xs">
          <summary className="cursor-pointer text-muted-foreground">Other events ({other.length})</summary>
          <ul className="mt-2 space-y-1">
            {other.map((e) => (
              <li key={e.id} className="flex justify-between gap-2">
                <span>
                  {humanize(e.event_type.replace(/\./g, "_"))} <span className="text-muted-foreground">by {e.actor}</span>
                </span>
                <span className="shrink-0 text-muted-foreground">{formatDateTime(e.ts)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
