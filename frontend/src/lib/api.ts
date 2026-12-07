// Thin API client. Session lives in an HttpOnly cookie (never readable by JS);
// the CSRF token cookie is echoed back in a header on state-changing requests.

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function csrfToken(): string {
  const match = document.cookie.split("; ").find((c) => c.startsWith("offernote_csrf="));
  return match ? decodeURIComponent(match.split("=")[1]) : "";
}

function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail))
      return detail.map((d) => (d && typeof d === "object" && "msg" in d ? String(d.msg) : String(d))).join("; ");
  }
  return fallback;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  if (method !== "GET") headers.set("X-CSRF-Token", csrfToken());

  const res = await fetch(path, { ...init, method, headers, credentials: "same-origin" });
  if (res.status === 204) return undefined as T;
  const body = res.headers.get("content-type")?.includes("application/json") ? await res.json() : null;
  if (!res.ok) throw new ApiError(res.status, errorMessage(body, `Request failed (${res.status})`));
  return body as T;
}

export const post = <T>(path: string, data?: unknown) =>
  api<T>(path, { method: "POST", body: data instanceof FormData ? data : data === undefined ? undefined : JSON.stringify(data) });

export const patch = <T>(path: string, data: unknown) => api<T>(path, { method: "PATCH", body: JSON.stringify(data) });

// ---------------------------------------------------------------- types (mirror backend schemas)

export type Role = "admin" | "analyst" | "reviewer" | "viewer";
export type Confidentiality = "public" | "internal" | "confidential";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  clearance: Confidentiality;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface Workspace {
  id: string;
  name: string;
  issuer_name: string;
  issue_type: "mainboard" | "sme";
  details_source: "auto" | "manual";
  status: "draft" | "processing" | "in_review" | "approved" | "archived";
  created_by: string;
  created_at: string;
  updated_at: string;
  document_count: number;
}

export type DocumentType =
  | "rhp"
  | "anchor_allocation"
  | "exchange_issue_info"
  | "rating_rationale"
  | "price_band_ad"
  | "market_snapshot"
  | "investment_policy"
  | "exposure_summary"
  | "output_template"
  | "previous_note"
  | "other";

export const DOCUMENT_TYPES: Record<DocumentType, string> = {
  rhp: "Red Herring Prospectus (RHP)",
  anchor_allocation: "Anchor allocation",
  exchange_issue_info: "Exchange issue information",
  rating_rationale: "Rating rationale",
  price_band_ad: "Price band advertisement",
  market_snapshot: "Market data snapshot",
  investment_policy: "Investment Policy extract",
  exposure_summary: "Capital market exposure",
  output_template: "Output template",
  previous_note: "Previous note (format reference)",
  other: "Other",
};

export interface DocumentRecord {
  id: string;
  workspace_id: string;
  doc_type: DocumentType;
  file_name: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  version_label: string;
  document_date: string | null;
  source_owner: string;
  confidentiality: Confidentiality;
  snapshot_retrieved_at: string | null;
  page_count: number | null;
  status: "uploaded" | "processing" | "parsed" | "failed";
  uploaded_by: string;
  ingested_at: string;
}

export type TextSource = "digital" | "ocr" | "pending_ocr" | "none";

export interface PageSummary {
  page_number: number;
  text_source: TextSource;
  char_count: number;
  table_count: number;
  ocr_confidence: number | null;
}

export interface PageDetail extends PageSummary {
  text: string;
  tables: { bbox: number[]; rows: string[][] }[] | null;
  width: number | null;
  height: number | null;
}

export interface Job {
  id: string;
  document_id: string;
  job_type: "parse" | "enrich";
  /** "parse", or the enrichment step running now: ocr, extract, llm, gaps, analyse, done */
  stage: string;
  status: "pending" | "running" | "completed" | "failed";
  next_page: number;
  total_pages: number;
  attempts: number;
  last_error: string | null;
  updated_at: string;
  completed_at: string | null;
}

export interface SystemStatus {
  llm_enabled: boolean;
  ocr_enabled: boolean;
  external_processing_max_level: Confidentiality;
}

export type FactStatus = "extracted" | "needs_review" | "validated" | "rejected" | "superseded";

export interface Fact {
  id: string;
  field_key: string;
  label: string;
  category: string;
  period: string;
  period_label: string;
  basis: string;
  unit: string;
  unit_label: string;
  value: unknown;
  display: string;
  items: string[];
  raw_value: string | null;
  raw_unit: string | null;
  document_id: string | null;
  document_name: string | null;
  doc_type: string | null;
  page_number: number | null;
  excerpt: string | null;
  method: "table" | "text_rule" | "llm" | "manual";
  confidence: number;
  status: FactStatus;
  version: number;
  supersedes_id: string | null;
  is_current: boolean;
  selected: boolean;
  reason: string | null;
  created_at: string;
  masked: boolean;
}

export interface FactGroup {
  field_key: string;
  period: string;
  selected_fact_id: string | null;
  conflict: boolean;
  candidate_ids: string[];
}

export interface FactsResponse {
  facts: Fact[];
  groups: FactGroup[];
  fiscal_years: string[];
  llm_enabled: boolean;
  llm_groups: { key: string; label: string }[];
}

export interface FieldDef {
  key: string;
  label: string;
  category: string;
  unit: string;
  unit_label: string;
  periodic: boolean;
  mandatory: "critical" | "non_critical" | "optional";
  applies_to: "all" | "mainboard" | "sme";
  market_data: boolean;
  help: string;
}

export interface FieldDictionary {
  version: string;
  categories: Record<string, string>;
  fields: FieldDef[];
}

export interface MetricInput {
  kind: string;
  field: string;
  label: string;
  period: string;
  value: string | null;
  source?: string | null;
  fact_id?: string | null;
  version?: number | null;
  uncertain?: boolean;
  reason?: string | null;
}

export type MetricStatus = "ok" | "not_meaningful" | "unavailable" | "not_applicable" | "error";

export interface Metric {
  id: string;
  key: string;
  label: string;
  category: string;
  period: string;
  period_label: string;
  value: string | null;
  unit: string;
  status: MetricStatus;
  formula: string;
  inputs: MetricInput[];
  message: string | null;
  computed_at: string;
}

export type TestStatus = "pass" | "fail" | "conditional" | "manual_review";

export interface ComplianceTest {
  rule_id: string;
  title: string;
  clause: string;
  threshold: string;
  actual: string;
  status: TestStatus;
  evidence: Record<string, unknown>[];
  message: string | null;
  utilisation: Record<string, string | null> | null;
}

export type Conclusion = "pass" | "breach" | "manual_review" | "conditional" | "blocked";

export interface ComplianceResponse {
  policy: { id: string; name: string; version_label: string; status: string; verified_at: string | null } | null;
  active_policy_id: string | null;
  outdated: boolean;
  conclusion: Conclusion;
  conclusion_text: string;
  analysed_at: string | null;
  tests: ComplianceTest[];
  reviews: { rule_id: string; note: string; reviewer: string | null; created_at: string }[];
}

export interface Candidate {
  fact_id: string;
  value: string;
  raw_value: string | null;
  raw_unit: string | null;
  source: string;
  document_id: string | null;
  page: number | null;
  method: string;
  confidence: number;
  source_rank: number;
  basis: string;
}

export interface ExceptionItem {
  id: string;
  kind: string;
  severity: "critical" | "major" | "minor";
  field_key: string | null;
  period: string | null;
  period_label: string;
  title: string;
  message: string;
  details: { candidates?: Candidate[]; suggested_fact_id?: string | null; hierarchy?: string; rule_id?: string } | null;
  status: "open" | "resolved" | "cleared";
  resolution: Record<string, string> | null;
  resolved_at: string | null;
  created_at: string;
}

export interface Overview {
  facts: number;
  selected: number;
  needs_review: number;
  validated: number;
  exceptions: { critical: number; major: number; minor: number };
  conclusion: Conclusion;
  conclusion_text: string;
  analysed_at: string | null;
  policy_outdated: boolean;
  latest_note: { id: string; version: number; status: NoteStatus; stale: boolean } | null;
  reports: number;
}

export type NoteStatus = "draft" | "in_review" | "approved" | "superseded";

export interface NoteFact {
  kind: "extracted";
  field: string;
  label: string;
  period: string;
  value: string;
  available: boolean;
  source: string | null;
  document_id?: string | null;
  page?: number | null;
  items?: string[];
}

export interface NoteCalc {
  kind: "calculated" | "compliance";
  metric?: string;
  rule_id?: string;
  label: string;
  value: string;
  formula?: string;
  clause?: string;
  threshold?: string;
  status: string;
  message?: string | null;
}

export interface NoteSection {
  key: string;
  title: string;
  facts: NoteFact[];
  calculations: NoteCalc[];
  narrative: string;
  narrative_source: "template" | "ai" | "human";
  unsupported_numbers: string[];
  reviewer_status: "pending" | "reviewed";
}

export interface NoteSummary {
  id: string;
  workspace_id: string;
  version: number;
  status: NoteStatus;
  narrative_source: string;
  change_reason: string | null;
  created_by: string | null;
  created_by_id: string;
  created_at: string;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  approval_note: string | null;
  stale: boolean;
}

export interface Note extends NoteSummary {
  sections: NoteSection[];
  recommendation: Record<string, string>;
  open_critical_exceptions?: number;
}

export interface Report {
  id: string;
  kind: string;
  version: number;
  file_name: string;
  ic_note_id: string | null;
  created_at: string;
  created_by: string | null;
  confidentiality: Confidentiality;
  stale: boolean;
}

export interface PolicyRule {
  id: string;
  title: string;
  clause: string;
  page: number | null;
  operator: string;
  params: Record<string, unknown>;
  applies_to: string;
  enabled: boolean;
}

export interface Policy {
  id: string;
  name: string;
  version_label: string;
  effective_from: string | null;
  status: "draft" | "active" | "retired";
  rules: PolicyRule[];
  source_reference: string | null;
  source_document_id: string | null;
  created_by: string | null;
  created_by_id: string;
  created_at: string;
  verified_by: string | null;
  verified_at: string | null;
}

export interface Exposure {
  id: string;
  category: string;
  category_label: string;
  name: string;
  limit_cr: string;
  utilised_cr: string;
  headroom_cr: string;
  as_of: string;
  source: string;
  is_current: boolean;
  supersedes_id: string | null;
  created_by: string | null;
  created_at: string;
}

export interface TemplateItem {
  key: string;
  title: string;
  enabled: boolean;
}

export interface Template {
  id: string;
  kind: "ic_note" | "ipo_working";
  name: string;
  version: number;
  config: { title: string; financial_years: number; disclaimer?: string; sections?: TemplateItem[]; sheets?: TemplateItem[] };
  is_active: boolean;
  created_at: string;
}

export interface Comment {
  id: string;
  entity_type: string;
  entity_id: string;
  body: string;
  author: string;
  created_at: string;
}

export interface AuditEvent {
  id: string;
  workspace_id: string | null;
  actor_label: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  reason: string | null;
  created_at: string;
}
