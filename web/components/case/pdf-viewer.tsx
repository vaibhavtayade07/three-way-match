"use client";

import { useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";

import { Skeleton } from "@/components/ui/primitives";
import { humanize } from "@/lib/format";
import type { Box } from "@/lib/types";

pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();

const FIELD_COLORS = ["#2f6b4f", "#2b6cb0", "#b7791f", "#9f3fbf", "#c05621", "#0f766e"];

export default function PdfViewer({
  url,
  boxes,
}: {
  url: string;
  boxes: { page_width?: number; page_height?: number; fields?: Record<string, Box[]> };
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(560);
  const [pages, setPages] = useState(1);
  const [hover, setHover] = useState<string | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => entry && setWidth(Math.max(280, Math.floor(entry.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const pageWidth = boxes.page_width ?? 0;
  const scale = pageWidth ? width / pageWidth : 1;
  const fields = Object.entries(boxes.fields ?? {});

  return (
    <div ref={wrap} className="w-full">
      {fields.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-1.5">
          {fields.map(([name], i) => (
            <button
              key={name}
              type="button"
              onMouseEnter={() => setHover(name)}
              onMouseLeave={() => setHover(null)}
              className="rounded-md border px-1.5 py-0.5 text-[11px]"
              style={{ borderColor: FIELD_COLORS[i % FIELD_COLORS.length], color: FIELD_COLORS[i % FIELD_COLORS.length] }}
            >
              {humanize(name)}
            </button>
          ))}
        </div>
      )}
      <Document file={url} onLoadSuccess={(d) => setPages(d.numPages)} loading={<Skeleton className="h-[480px] w-full" />}>
        {Array.from({ length: pages }).map((_, p) => (
          <div key={p} className="relative mb-2 overflow-hidden rounded-md border border-border bg-white">
            <Page pageNumber={p + 1} width={width} renderTextLayer={false} renderAnnotationLayer={false} />
            {fields.map(([name, bs], i) =>
              bs
                .filter((b) => b.page === p)
                .map((b, j) => {
                  const color = FIELD_COLORS[i % FIELD_COLORS.length];
                  const active = hover === null || hover === name;
                  return (
                    <div
                      key={`${name}-${j}`}
                      title={humanize(name)}
                      className="pointer-events-none absolute rounded-sm transition-opacity"
                      style={{
                        left: b.x0 * scale - 2,
                        top: b.top * scale - 2,
                        width: (b.x1 - b.x0) * scale + 4,
                        height: (b.bottom - b.top) * scale + 4,
                        border: `1.5px solid ${color}`,
                        background: `${color}22`,
                        opacity: active ? 1 : 0.15,
                      }}
                    />
                  );
                }),
            )}
          </div>
        ))}
      </Document>
    </div>
  );
}
