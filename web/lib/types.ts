export type Role = "ap_clerk" | "ap_owner" | "auditor";
export type Severity = "info" | "minor" | "major" | "critical";
export type CaseStatus =
  | "received"
  | "extracting"
  | "matching"
  | "deciding"
  | "awaiting_approval"
  | "approved"
  | "posted"
  | "rejected"
  | "observed"
  | "failed";

export interface User {
  id: string;
  email: string;
  role: Role;
  display_name: string;
}

export interface AgentLevel {
  level: string;
  name: string;
  description: string;
  enabled: boolean;
}

export interface AgentProfile {
  agent_id: string;
  name: string;
  description: string;
  owner: { email: string | null; display_name: string | null };
  autonomy_level: string;
  updated_at: string;
  levels: AgentLevel[];
}

export interface CaseSummary {
  id: string;
  status: CaseStatus;
  decision: string | null;
  auto_execute: boolean | null;
  required_approver_role: Role | null;
  blocking_codes: string[];
  max_severity: Severity | null;
  waiting_reason: string | null;
  grand_total: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  vendor_id: string | null;
  vendor_name: string | null;
  autonomy_level: string;
  duplicate_file: boolean;
  error: string | null;
  created_at: string | null;
  decided_at: string | null;
  closed_at: string | null;
  filename?: string | null;
}

export interface ExceptionItem {
  code: string;
  severity: Severity;
  line_no: number | null;
  message: string;
  details: Record<string, unknown>;
}

export interface LineMatch {
  invoice_line_no: number;
  description: string;
  po_number: string | null;
  po_line_no: number | null;
  item_code: string | null;
  method: string;
  score: string | null;
  po_qty: string | null;
  grn_accepted: string | null;
  grn_rejected: string | null;
  already_invoiced: string | null;
  invoiced_qty: string;
  po_price: string | null;
  invoice_price: string;
  po_gst_rate: string | null;
  invoice_gst_rate: string;
  status: "ok" | "info" | "minor" | "major" | "critical" | "unmatched";
  reason: string | null;
}

export interface MatchResult {
  vendor_id: string | null;
  po_numbers: string[];
  line_matches: LineMatch[];
  exceptions: ExceptionItem[];
  grand_total: string;
  applied_memory_ids: string[];
}

export interface TimelineEvent {
  id: number;
  ts: string;
  actor: string;
  event_type: string;
  payload: Record<string, unknown>;
}

export interface Permission {
  allowed: boolean;
  reason: string | null;
}

export interface Box {
  page: number;
  x0: number;
  top: number;
  x1: number;
  bottom: number;
}

export interface CandidateLine {
  po_number: string;
  line_no: number;
  item_code: string;
  description: string;
  hsn_code: string;
  uom: string;
  qty_ordered: string;
  unit_price: string;
  gst_rate: string;
}

export interface CaseDetail extends CaseSummary {
  vendor: { id: string; code: string; legal_name: string; gstin: string; payment_terms_days: number } | null;
  file: { filename: string | null; url: string; sha256: string | null };
  policy_version_hash: string;
  extracted: Record<string, unknown> | null;
  boxes: { page_width?: number; page_height?: number; fields?: Record<string, Box[]> };
  match: MatchResult | null;
  decision_detail: {
    outcome: string;
    auto_execute: boolean;
    autonomy_level: string;
    rule: string;
    reason: string;
    required_approver_role: Role | null;
    blocking_codes: string[];
    policy_version: number;
    policy_hash: string;
  } | null;
  execution: {
    posted: boolean;
    already_posted: boolean;
    idempotency_key: string | null;
    ledger_entry_id: string | null;
    payment_status: string | null;
    due_date: string | null;
    blocked_reason: string | null;
    notifications: string[];
  } | null;
  writeup: {
    summary: string;
    email_draft: string | null;
    explanations: { code: string; line_no: string; text: string }[];
    generated_by: string;
    prompt_versions: Record<string, string>;
  } | null;
  applied_memory: { id: number; kind: string; scope: string; content: Record<string, unknown>; status: string }[];
  proposed_memory: { id: number; kind: string; content: Record<string, unknown>; status: string }[];
  human_actions: { action: string; user: string; comment: string; at: string }[];
  timeline: TimelineEvent[];
  llm_usage: { calls: number; tokens_in: number; tokens_out: number; cost_estimate: string };
  permissions: { approve: Permission; reject: Permission; edit: Permission };
  candidate_po_lines: CandidateLine[];
}

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface MemoryItem {
  id: number;
  scope: string;
  vendor_id: string | null;
  kind: string;
  content: Record<string, unknown>;
  created_from_case_id: string | null;
  created_by: string;
  owner: string;
  status: "proposed" | "active" | "revoked" | "expired";
  created_at: string;
  expires_at: string;
  decided_by: string | null;
  decided_at: string | null;
}

export interface AuditItem {
  id: number;
  ts: string;
  case_id: string | null;
  actor: string;
  event_type: string;
  payload: Record<string, unknown>;
  hash: string;
  prev_hash: string;
}

export interface Metrics {
  cases_total: number;
  cases_today: number;
  by_status: Record<string, number>;
  posted: number;
  auto_posted: number;
  auto_posted_pct: number | null;
  value_on_hold: string;
  awaiting_approval: number;
  exceptions_by_type: { code: string; total: number; info?: number; minor?: number; major?: number; critical?: number }[];
  median_seconds_to_decision: number | null;
  median_seconds_to_close: number | null;
}
