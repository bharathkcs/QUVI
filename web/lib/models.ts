/** Response shapes for the screens that list or open items, packages, alerts, runs and settings.
 *  They mirror the FastAPI routes under backend/app/api. Fields the backend may omit are optional. */

export interface RiskBrief { p_late: number }
export interface ArrivalRange { p10: string; p50: string; p90: string }
export interface WhatIfAction { action: string; label: string; days_saved_p50: number; p_late_after: number }
export interface Driver { text: string }

export interface RiskResult extends RiskBrief {
  arrival: ArrivalRange;
  required_on_site: string;
  narrative?: string;
  drivers: Driver[];
  actions: WhatIfAction[];
}
export interface WhatIfResult { p_late: number; arrival: ArrivalRange }
export interface LeadTimeResult {
  weeks?: { p10: number; p50: number; p90: number };
  vendor_quote_weeks?: number | null;
  release_date: string;
  release_date_basis: string;
  method: string;
  drivers: Driver[];
}
export interface Described<R> { status?: string; summary?: string; result: R }

export interface SubmittalCheck {
  req_code?: string; parameter: string; verdict: string; spec?: string; submittal?: string | null; rule?: string | null;
  spec_source_id?: string | null; submittal_source_id?: string | null;
}
export interface Evidence { id: string; type?: string; filename?: string; document?: string; page?: number; line?: number | null; bbox?: [number, number, number, number] | null; quote?: string | null; agent?: string }
export interface SubmittalEnvelope {
  summary: string;
  sources: Evidence[];
  result: { overall: string; checks: SubmittalCheck[]; not_in_submittal: string[]; not_in_spec: string[]; comment_draft: string[] };
}
export interface Alternative {
  product: string; manufacturer?: string | null; all_mandatory_met: boolean; requirements_met: number; requirements_total: number;
  needs_review: string[]; checks: { parameter: string; spec: string; verdict: string; rule?: string | null }[];
}
export interface AlternativesEnvelope {
  summary: string;
  result: {
    alternatives: Alternative[];
    request_draft?: { subject: string; body: string } | null;
    category_lead_time?: { low_weeks: number; high_weeks: number } | null;
  };
}

export interface AlertEvent { group_id?: string; location?: string; category?: string; sources_count?: number }
export interface AlertRow {
  id: string; message: string; severity: number; status: string; created_at: string;
  affected_items?: string[]; channels?: string[]; event?: AlertEvent | null;
}
export interface WorldEvent {
  id: string; location: string; category: string; severity_final: number; sources_count: number; status: string; capped_single_source?: boolean;
}

export interface ItemRow {
  id: string; code: string; name: string; vendor?: string | null; category?: string | null; rating_class?: string | null;
  required_on_site?: string | null; date_needed?: boolean; submittal_state?: string | null; risk?: RiskBrief | null;
  quoted_lead_time_weeks?: number | null; origin_city?: string | null; route?: string[]; total_float_days?: number | null;
  shipped_eta?: string | null; eta_source?: string | null; tracking?: { carrier?: string; number?: string; ship_date?: string } | null;
}
export interface ItemDetail extends ItemRow {
  alerts: AlertRow[];
  lead_time?: Described<LeadTimeResult> | null;
  risk?: (Described<RiskResult> & RiskBrief) | null;
  submittal?: SubmittalEnvelope | null;
  alternatives?: AlternativesEnvelope | null;
}
export interface PassportEvent { event: string; at: string; agent: string; summary: string }

export interface PackageRow {
  id: string; code: string; title: string; category: string; status: string; rfq_ref: string; deadline?: string | null;
  awarded_vendor?: string | null; award_reason?: string | null; opened_early_by?: string | null;
}
export interface BidRow { id: string; vendor: string; version: number; late?: boolean; received_at: string; receipt_no: string; status: string }
export interface TrackerRow { id: string; vendor: string; email: string; status: string; opened_at?: string | null; submitted_at?: string | null }
export interface BidsResponse { bids: BidRow[]; tracker: TrackerRow[]; not_yet_submitted: string[] }
export interface VendorRow { id?: string; name: string; label: string }
export interface Clarification { id: string; vendor?: string | null; created_at: string; question: string; answer?: string | null; shared_with_all?: boolean }
export interface PendingDecision {
  id: string; type: string;
  subject: { package_code: string; recommended?: string; summary?: string; options?: string[] };
}
export interface LevAdder { scope: string; amount: number; basis: string; source_ids: string[] }
export interface LevCondition { category: string; text: string; source_ids: string[] }
export interface LevVendor {
  vendor: string; quoted_total: number | null; leveled_total: number | null; quoted_source_id?: string | null;
  delivery_weeks?: number | null; trust_label?: string; adders: LevAdder[]; conditions: LevCondition[];
}
export interface HiddenText { document?: string; filename?: string; page?: number; line?: number | null; bbox?: [number, number, number, number] | null; text?: string }
export interface LevResult {
  vendors: LevVendor[];
  recommended?: { vendor: string; reason: string; narrative?: string } | null;
  suspicious_content: HiddenText[];
  clarification_drafts: string[];
}
export interface LevelingEnvelope { result: LevResult; sources: Evidence[]; confidence?: number | null }
export interface VendorCheck { type: string; result: string; evidence?: string; source_name?: string | null }
/** TRACK03 Step 6: pre-qualification scorecard (Vendor trust). */
export interface ScorecardArea {
  status: string; evidence: string[]; source_url: string | null; sources: { name: string; url: string | null }[];
  checked_at: string | null; reason: string; checks: string[];
}
export interface Scorecard {
  overall: string; reasons: string[]; confidence: number; mode: "mock" | "live"; label: string;
  areas: Record<string, ScorecardArea>; provider?: string | null; checked_at?: string | null;
}
/** TRACK03 Step 7: Vendor discovery result. */
export interface FoundCompany {
  name: string; website: string | null; location: string | null; why_relevant: string; confidence: number; flags: string[];
  sources: { name: string; url: string }[];
}
export interface DiscoveryEnvelope { summary: string; handoff_reason?: string | null; warnings?: string[]; result: { companies: FoundCompany[] } }
export interface VendorDetail {
  label: string; checks: VendorCheck[];
  assessment?: { result?: {
    checks_completed_pct?: number;
    reasons?: { code: string; text: string; severity?: string }[];
    next_steps?: { text: string; email_draft: { subject: string; body: string } }[];
    scorecard?: Scorecard;
  } };
}
export interface InvitePreview { id: string; email: string; preview: { subject: string; body: string }; link?: string }

export interface Proposals {
  packages: { code: string; title: string; source: { filename: string; page: number } }[];
  items: { code: string; name: string; required_on_site?: string | null; source: { file: string; row: number } }[];
  questions: { item_code: string; question: string }[];
}

export interface RunRow {
  id: string; agent: string; status: string; trigger?: string; started_at: string; latency_ms?: number | null; subject?: string | null;
  summary?: string; envelope?: RunEnvelope;
}
export interface RunEnvelope {
  summary?: string; handoff_reason?: string; confidence?: number | null; warnings?: string[]; agent_version?: string;
  sources?: Evidence[];
  run_meta?: { models?: string[]; cost_usd?: number; latency_ms?: number };
}
export interface RunsPage { items: RunRow[]; dead_letter?: { id: string; event: string; error: string; attempts?: number }[]; next_cursor?: string | null }

export interface DocRow {
  id: string; filename: string; kind: string; vendor_name?: string | null; pages?: number | null; package_id?: string | null;
  suspicious_content: { text?: string }[];
}

export interface RoleModel { local?: string; cloud?: string; available?: boolean }
export interface MlModel { active?: boolean; metrics: Record<string, number>; limitations?: string | string[] }
export interface AiModels {
  llm_configured?: boolean; mode?: string; budget_usd?: number; spent_usd_month?: number | string; budget_state?: string;
  roles?: Record<string, RoleModel>; ml_models?: Record<string, MlModel>;
}
export interface SettingsResponse {
  ai_models: AiModels;
  profile: { name: string; email: string; phone?: string | null; theme: string; language?: string };
  preferences?: Record<string, unknown>;
  project?: { settings?: Record<string, unknown> };
  about: { app_version: string };
}
/** Step 2: the last mailbox check ("Last checked 14:05, 3 emails read") or the poll error. */
export interface MailboxStatus { status: string; last_checked_at: string | null; last_read: number | null; error: string | null }
export interface Integrations {
  email?: Record<string, IntegrationMailbox>; smtp_configured?: boolean; twilio_configured?: boolean; imap_account?: string | null;
  imap_status?: MailboxStatus | null;
}

export type AskSource = Evidence & { verified?: boolean };
export interface AnswerClaim { text: string; source_ids?: string[] }
/** One entry of the newer `citations` list: where a claim comes from (a document line or a saved agent result). */
export interface AskCitation {
  id: string; label?: string; type?: string; document?: string; document_id?: string | null; page?: number | null; line_start?: number | null;
  bbox?: [number, number, number, number] | null; quote?: string | null; agent?: string | null; verified?: boolean;
}
export interface AskAnswer {
  status?: string; refused_action?: boolean; abstain?: boolean; abstain_reason?: string | null; answer: string;
  sources?: AskSource[]; claims?: AnswerClaim[]; confidence?: number | null; follow_ups?: string[];
  grounding_report?: { status?: string };
  /** Newer payload (additive): markdown with GitHub tables, three follow-ups, citation list. */
  answer_markdown?: string; followups?: string[]; citations?: AskCitation[];
  /** Set when the AI did not write this answer (off, failed or unchecked): the reply is a summary from the saved results. */
  ai_notice?: string;
}

export interface PortalData {
  project: string; vendor: string; closed: boolean; closes_at?: string | null;
  package: { rfq_ref: string; title: string };
  spec_files: { id: string; filename: string }[];
  submissions: { version: number; receipt_no: string; received_at: string }[];
  scope_lines: { code: string; description: string }[];
  boq_lines?: { item_no: number | string; item: string; qty: number; unit: string }[];
  language_options?: { code: string; label: string }[];
  clarifications: { question: string; answer: string }[];
}
export interface PortalReceipt { receipt_no: string; version: number; received_at: string }
export interface IntegrationMailbox { connected?: boolean }
