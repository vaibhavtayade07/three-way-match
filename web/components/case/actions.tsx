"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Pencil, X } from "lucide-react";
import { useState } from "react";

import { Button, Dialog, Label, Select, Textarea } from "@/components/ui/primitives";
import { ApiError, post } from "@/lib/api";
import { formatINR } from "@/lib/format";
import type { CaseDetail } from "@/lib/types";

function Reason({ text }: { text: string | null }) {
  if (!text) return null;
  return <p className="text-[11px] leading-snug text-muted-foreground">{text}</p>;
}

export function ActionBar({ c }: { c: CaseDetail }) {
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lines = c.match?.line_matches ?? [];
  const [overrides, setOverrides] = useState<Record<number, string>>({});

  const act = useMutation({
    mutationFn: (body: object) => post(`/cases/${c.id}/actions`, body),
    onSuccess: () => {
      setError(null);
      setEditing(false);
      setComment("");
      qc.invalidateQueries({ queryKey: ["case", c.id] });
      qc.invalidateQueries({ queryKey: ["cases"] });
      qc.invalidateQueries({ queryKey: ["metrics"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Action failed"),
  });

  const p = c.permissions;
  const anyAllowed = p.approve.allowed || p.reject.allowed || p.edit.allowed;

  return (
    <div className="space-y-3" data-testid="action-bar">
      {anyAllowed && (
        <Textarea
          rows={2}
          placeholder="Comment (required to reject)…"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          aria-label="Comment"
        />
      )}
      <div className="grid grid-cols-3 gap-1.5 [&_button]:px-2">
        <div className="space-y-1">
          <Button
            className="w-full"
            disabled={!p.approve.allowed}
            loading={act.isPending && act.variables && (act.variables as { action: string }).action === "approve"}
            onClick={() => act.mutate({ action: "approve", comment })}
            title={p.approve.reason ?? undefined}
          >
            <Check className="h-4 w-4" /> Approve
          </Button>
        </div>
        <div className="space-y-1">
          <Button
            variant="outline"
            className="w-full"
            disabled={!p.reject.allowed || comment.trim().length < 3}
            onClick={() => act.mutate({ action: "reject", comment })}
            title={p.reject.reason ?? (comment.trim().length < 3 ? "Add a comment to reject" : undefined)}
          >
            <X className="h-4 w-4" /> Reject
          </Button>
        </div>
        <div className="space-y-1">
          <Button variant="outline" className="w-full" disabled={!p.edit.allowed} onClick={() => setEditing(true)} title={p.edit.reason ?? undefined}>
            <Pencil className="h-4 w-4" /> Edit match
          </Button>
        </div>
      </div>
      <div data-testid="disabled-reasons">
        {!p.approve.allowed && <Reason text={p.approve.reason} />}
        {p.approve.allowed && !p.reject.allowed && <Reason text={p.reject.reason} />}
      </div>
      {error && (
        <p role="alert" className="text-xs text-critical">
          {error}
        </p>
      )}

      <Dialog open={editing} onClose={() => setEditing(false)} title="Edit match" wide>
        <p className="mb-3 text-xs text-muted-foreground">
          Link invoice lines to the right PO lines. The Matcher re-runs with your choice, and the system proposes a
          memory so the owner can teach the agent this alias.
        </p>
        <div className="space-y-3">
          {lines.map((lm) => (
            <div key={lm.invoice_line_no} className="grid gap-1 sm:grid-cols-2 sm:items-center">
              <Label>
                Line {lm.invoice_line_no}: <span className="text-foreground">{lm.description}</span>
              </Label>
              <Select
                aria-label={`PO line for invoice line ${lm.invoice_line_no}`}
                value={overrides[lm.invoice_line_no] ?? (lm.po_number ? `${lm.po_number}#${lm.po_line_no}` : "")}
                onChange={(e) => setOverrides({ ...overrides, [lm.invoice_line_no]: e.target.value })}
              >
                <option value="">— not matched —</option>
                {c.candidate_po_lines.map((pl) => (
                  <option key={`${pl.po_number}#${pl.line_no}`} value={`${pl.po_number}#${pl.line_no}`}>
                    {pl.po_number} · {pl.line_no} · {pl.item_code} · {pl.description} · {formatINR(pl.unit_price)}
                  </option>
                ))}
              </Select>
            </div>
          ))}
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setEditing(false)}>
            Cancel
          </Button>
          <Button
            loading={act.isPending}
            disabled={Object.values(overrides).filter(Boolean).length === 0}
            onClick={() =>
              act.mutate({
                action: "edit",
                comment: comment || "Match corrected by reviewer",
                edits: {
                  line_overrides: Object.entries(overrides)
                    .filter(([, v]) => v)
                    .map(([line, v]) => {
                      const [po_number, po_line_no] = v.split("#");
                      return { invoice_line_no: Number(line), po_number, po_line_no: Number(po_line_no) };
                    }),
                },
              })
            }
          >
            Re-run match
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
