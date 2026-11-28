"use client";

import { useQueryClient } from "@tanstack/react-query";
import { FileUp } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { PageTitle } from "@/components/app-shell";
import { StatusBadge } from "@/components/status";
import { Card, CardHeader, EmptyState, Table, Td, Th } from "@/components/ui/primitives";
import { ApiError, api, upload } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useMe } from "@/lib/hooks";
import type { CaseSummary } from "@/lib/types";

interface Row {
  key: string;
  filename: string;
  caseId?: string;
  status: string;
  step?: string;
  error?: string;
  sameFile?: boolean;
}

const SETTLED = ["awaiting_approval", "posted", "rejected", "observed", "failed"];

function useCaseStream(row: Row, update: (patch: Partial<Row>) => void) {
  useEffect(() => {
    if (!row.caseId || SETTLED.includes(row.status)) return;
    const caseId = row.caseId;
    let poll: ReturnType<typeof setInterval> | undefined;
    const es = new EventSource(`/api/cases/${caseId}/events`);
    es.addEventListener("step", (e) => {
      const data = JSON.parse((e as MessageEvent).data) as { event_type: string; payload: { node?: string } };
      if (data.event_type === "agent.step.started" && data.payload.node) update({ step: data.payload.node });
    });
    es.addEventListener("status", (e) => {
      const { status } = JSON.parse((e as MessageEvent).data) as { status: string };
      update({ status });
      if (SETTLED.includes(status)) es.close();
    });
    es.onerror = () => {
      // SSE unavailable (proxy, network): fall back to polling.
      es.close();
      poll = setInterval(async () => {
        try {
          const c = await api<CaseSummary>(`/cases/${caseId}`);
          update({ status: c.status });
          if (SETTLED.includes(c.status) && poll) clearInterval(poll);
        } catch {
          /* keep polling */
        }
      }, 1500);
    };
    return () => {
      es.close();
      if (poll) clearInterval(poll);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [row.caseId]);
}

function UploadRow({ row, update }: { row: Row; update: (patch: Partial<Row>) => void }) {
  useCaseStream(row, update);
  return (
    <tr data-testid="upload-row">
      <Td className="font-mono text-xs">{row.filename}</Td>
      <Td>
        {row.error ? (
          <span className="text-xs text-critical">{row.error}</span>
        ) : (
          <div className="flex items-center gap-2">
            <StatusBadge status={row.status} />
            {row.step && !SETTLED.includes(row.status) && (
              <span className="text-xs text-muted-foreground">{humanize(row.step)}…</span>
            )}
            {row.sameFile && <span className="text-xs text-minor">same file uploaded before</span>}
          </div>
        )}
      </Td>
      <Td className="text-right">
        {row.caseId && (
          <Link href={`/cases/${row.caseId}`} className="text-xs text-primary hover:underline">
            Open case
          </Link>
        )}
      </Td>
    </tr>
  );
}

export default function UploadPage() {
  const me = useMe();
  const qc = useQueryClient();
  const [rows, setRows] = useState<Row[]>([]);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const canUpload = me.data && me.data.user.role !== "auditor";

  const patch = useCallback((key: string, p: Partial<Row>) => {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...p } : r)));
  }, []);

  async function send(files: FileList | File[]) {
    const list = Array.from(files).slice(0, 50);
    for (const file of list) {
      const key = `${file.name}-${crypto.randomUUID()}`;
      setRows((rs) => [{ key, filename: file.name, status: "received" }, ...rs]);
      const form = new FormData();
      form.append("file", file);
      try {
        const res = await upload<{ case_id: string; same_file_uploaded_before: boolean }>("/invoices", form);
        patch(key, { caseId: res.case_id, sameFile: res.same_file_uploaded_before });
      } catch (err) {
        patch(key, { error: err instanceof ApiError ? err.detail : "Upload failed", status: "failed" });
      }
    }
    qc.invalidateQueries({ queryKey: ["metrics"] });
  }

  return (
    <div>
      <PageTitle title="Upload invoices" subtitle="Drop supplier invoice PDFs (text-based, up to 10 MB, 50 at a time)." />
      {!canUpload && me.data && (
        <Card className="mb-4 p-4 text-sm text-muted-foreground">Auditors have read-only access and cannot upload.</Card>
      )}
      <Card
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          if (canUpload) send(e.dataTransfer.files);
        }}
        className={`flex flex-col items-center justify-center gap-3 border-2 border-dashed p-10 text-center transition-colors ${drag ? "border-primary bg-accent" : ""}`}
      >
        <FileUp className="h-8 w-8 text-muted-foreground" aria-hidden />
        <p className="text-sm">Drag and drop PDFs here, or</p>
        <button
          type="button"
          disabled={!canUpload}
          onClick={() => input.current?.click()}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
        >
          Choose files
        </button>
        <input
          ref={input}
          data-testid="file-input"
          type="file"
          accept="application/pdf"
          multiple
          hidden
          onChange={(e) => e.target.files && send(e.target.files)}
        />
        <p className="text-xs text-muted-foreground">
          Try the synthetic invoices in <code className="font-mono">data/golden/invoices/</code>.
        </p>
      </Card>

      <Card className="mt-4">
        <CardHeader title="This session" subtitle="Live status from the agent pipeline" />
        {rows.length === 0 ? (
          <EmptyState title="No uploads yet" />
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>File</Th>
                <Th>Status</Th>
                <Th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <UploadRow key={r.key} row={r} update={(p) => patch(r.key, p)} />
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </div>
  );
}
