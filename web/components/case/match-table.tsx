"use client";

import { Badge, type Tone } from "@/components/ui/primitives";
import { formatINR, formatQty, humanize } from "@/lib/format";
import type { ExceptionItem, LineMatch } from "@/lib/types";
import { cn } from "@/lib/utils";

const CELL_TONE: Record<string, string> = {
  info: "bg-info-bg text-info",
  minor: "bg-minor-bg text-minor",
  major: "bg-major-bg text-major",
  critical: "bg-critical-bg text-critical",
};

const METHOD: Record<string, string> = {
  item_code: "by item code",
  fuzzy: "by description",
  llm: "LLM picked among candidates",
  memory: "by learned alias",
  human: "by reviewer",
  none: "not matched",
};

function cellClass(codes: string[], exceptions: ExceptionItem[]): string {
  const hit = exceptions.find((e) => codes.includes(e.code));
  return hit ? CELL_TONE[hit.severity] ?? "" : "";
}

function Pair({ label, po, inv, cls }: { label: string; po: string; inv: string; cls: string }) {
  return (
    <td className={cn("border-b border-border px-2 py-2 text-right", cls)}>
      <div className="font-medium">{inv}</div>
      <div className="text-[10px] text-muted-foreground" title={label}>
        PO {po}
      </div>
    </td>
  );
}

/** One row per invoice line: PO qty / GRN accepted / invoiced, PO vs invoice price, PO vs invoice GST. */
export function MatchTable({ lines, exceptions }: { lines: LineMatch[]; exceptions: ExceptionItem[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="num w-full min-w-[500px] text-xs" data-testid="match-table">
        <thead>
          <tr className="text-left text-muted-foreground">
            <th className="border-b border-border px-2 py-2 font-medium">Invoice line → PO line</th>
            <th className="border-b border-border px-2 py-2 text-right font-medium" title="PO qty / GRN accepted / invoiced">
              PO · GRN · Inv qty
            </th>
            <th className="border-b border-border px-2 py-2 text-right font-medium">Price (inv / PO)</th>
            <th className="border-b border-border px-2 py-2 text-right font-medium">GST (inv / PO)</th>
            <th className="border-b border-border px-2 py-2 font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((lm) => {
            const exc = exceptions.filter((e) => e.line_no === lm.invoice_line_no);
            const qtyCls = cellClass(["QTY_OVER_BILLED", "REJECTED_GOODS_BILLED", "PARTIAL_DELIVERY", "MISSING_GRN"], exc);
            const priceCls = cellClass(["PRICE_VARIANCE"], exc);
            const gstCls = cellClass(["TAX_RATE_MISMATCH"], exc);
            const tone: Tone = lm.status === "unmatched" ? "critical" : lm.status === "ok" ? "ok" : (lm.status as Tone);
            const rejected = lm.grn_rejected && Number(lm.grn_rejected) > 0;
            return (
              <tr key={lm.invoice_line_no} className="align-top">
                <td className="max-w-72 border-b border-border px-2 py-2">
                  <div className="font-sans text-[13px]">
                    <span className="mr-1 text-muted-foreground">{lm.invoice_line_no}.</span>
                    {lm.description}
                  </div>
                  <div className="mt-0.5 text-muted-foreground" title={lm.reason ?? ""}>
                    {lm.po_number ? (
                      <>
                        {lm.po_number}/{lm.po_line_no} · {lm.item_code} · {METHOD[lm.method] ?? lm.method}
                      </>
                    ) : (
                      <span className="text-critical">{lm.reason ?? "not matched"}</span>
                    )}
                  </div>
                </td>
                <td className={cn("border-b border-border px-2 py-2 text-right whitespace-nowrap", qtyCls)}>
                  <span className="text-muted-foreground">{formatQty(lm.po_qty)} · </span>
                  <span>{formatQty(lm.grn_accepted)}</span>
                  <span className="text-muted-foreground"> · </span>
                  <span className="font-semibold">{formatQty(lm.invoiced_qty)}</span>
                  {rejected && <div className="text-[10px] text-critical">{formatQty(lm.grn_rejected)} rejected at GRN</div>}
                </td>
                <Pair label="PO unit price" po={formatINR(lm.po_price, false)} inv={formatINR(lm.invoice_price, false)} cls={priceCls} />
                <Pair
                  label="PO GST rate"
                  po={lm.po_gst_rate ? `${formatQty(lm.po_gst_rate)}%` : "—"}
                  inv={`${formatQty(lm.invoice_gst_rate)}%`}
                  cls={gstCls}
                />
                <td className="border-b border-border px-2 py-2">
                  <Badge tone={tone}>{lm.status === "ok" ? "OK" : humanize(lm.status)}</Badge>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
