/** Formatting helpers. Money arrives from the API as decimal strings and is never parsed to float for math. */

/** Indian digit grouping on a decimal string: "1234567.5" → "12,34,567.50". */
export function formatINR(value: string | number | null | undefined, withSymbol = true): string {
  if (value === null || value === undefined || value === "") return "—";
  const raw = String(value).trim();
  const negative = raw.startsWith("-");
  const [intPartRaw, fracRaw = ""] = raw.replace("-", "").split(".");
  const intPart = (intPartRaw ?? "0").replace(/^0+(?=\d)/, "");
  const frac = (fracRaw + "00").slice(0, 2);
  let grouped = intPart;
  if (intPart.length > 3) {
    const head = intPart.slice(0, -3);
    const tail = intPart.slice(-3);
    grouped = head.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + tail;
  }
  return `${negative ? "-" : ""}${withSymbol ? "₹" : ""}${grouped}.${frac}`;
}

export function formatQty(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return String(value).replace(/\.0+$/, "").replace(/(\.\d*?)0+$/, "$1");
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  if (seconds < 3600) return `${(seconds / 60).toFixed(1)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

export function humanize(code: string): string {
  return code
    .toLowerCase()
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

export function shortId(id: string): string {
  return id.slice(0, 8);
}
