/** Shapes shared by the answer-first home, the proof page, the evidence viewer and the trust panels.
 *  They mirror the backend responses (backend/app/api/routes_proof.py, routes_trust.py, routes_schedule.py). Every field
 *  the backend may leave out is optional: the UI shows "not generated yet" instead of inventing a value. */

export type Readiness = "READY" | "READY_WITH_CONDITIONS" | "NOT_READY";

/** `GET /api/v1/packages/{id}/answer` (F-01). 404 until the package has a comparison. */
export interface PackageAnswer {
  package_id: string;
  package_code: string;
  title?: string;
  can_award: boolean;
  /** "Yes, Vendor C, INR 4.00 Cr." or "Not yet. <first blocker>" */
  answer_text: string;
  vendor?: string | null;
  leveled_total?: number | null;
  award_readiness: Readiness;
  comparable_vendors?: number;
  conditions?: string[];
  blockers?: string[];
  clarifications?: number;
  primary_action: "award" | "send_clarification";
  decision_id?: string | null;
  decision_status?: string | null;
  run_id?: string | null;
  decided_by?: string;
}

/** A cited source: a document line (with a bbox in PDF points) or a computed value with its inputs. */
export interface SourceItem {
  id?: string;
  type?: "document" | "computation" | string;
  filename?: string;
  document_id?: string;
  page?: number;
  line_start?: number;
  line_end?: number | null;
  bbox?: [number, number, number, number] | null;
  quote?: string | null;
  description?: string | null;
  verified?: boolean;
  verify_status?: string | null;
  computed?: boolean;
  inputs?: Record<string, unknown>[];
}

export interface WaterfallStep {
  step: string;
  label: string;
  amount: number | null;
  running_total: number | null;
  computed?: boolean;
  source_ids?: string[];
  scope?: string;
  basis?: string;
}

export interface WaterfallVendor {
  vendor: string;
  status: "comparable" | "not_comparable" | "insufficient_data" | string;
  quoted_total: number | null;
  leveled_total: number | null;
  block_reasons: string[];
  steps: WaterfallStep[];
}

/** `GET /api/v1/packages/{id}/leveling/waterfall` (F-02). */
export interface Waterfall { package_code: string; run_id?: string | null; vendors: WaterfallVendor[]; sources: SourceItem[] }

export type ClauseStatus = "COMPLIES" | "DEVIATES" | "MISSING" | "NOT_ASSESSED" | "NEEDS_REVIEW";

export interface Clause {
  req_code: string | null;
  parameter: string | null;
  status: ClauseStatus | string | null;
  mandatory?: boolean;
  operator?: string | null;
  spec_value?: unknown;
  spec_unit?: string | null;
  offered_value?: unknown;
  offered_unit?: string | null;
  basis?: string | null;
  reason?: string | null;
  source_ids?: string[];
  evidence?: unknown;
}

/** `GET /api/v1/items/{id}/clauses` (F-04). */
export interface ClauseMatrix {
  item_code: string;
  overall?: string | null;
  coverage: { checked: number; total: number; not_assessed?: number };
  status_counts?: Record<string, number>;
  unreadable_pages?: number[];
  clauses: Clause[];
  run_id?: string | null;
  sources: SourceItem[];
}

export interface CpmNode {
  code: string;
  early_start: number;
  early_finish: number;
  late_start: number;
  late_finish: number;
  total_float: number;
  planned_arrival: number;
  latest_arrival_date?: string | null;
}

/** `GET /api/v1/projects/{id}/critical-path` (F-05). */
export interface CriticalPath {
  start_date: string;
  excluded?: { code: string; reason: string }[];
  cpm: { nodes: CpmNode[]; critical_path: string[]; finish_date?: string | null; finish_days?: number };
  mc?: { n?: number; finish_p50_days?: number; finish_p80_days?: number; finish_p80_date?: string; p_finish_after_plan?: number };
  ranking: { item: string; delay_caused_days: number; p_late?: number }[];
  plan_basis?: string;
}

/** `GET /api/v1/decisions/{id}` (F-06, X-03). */
export interface DecisionRecord {
  id: string;
  type?: string;
  status: string;
  stale: boolean;
  stale_reason?: string | null;
  chosen?: string | null;
  decided_by?: string | null;
  inputs_hash?: string | null;
  current_inputs_hash?: string | null;
  rules_version?: string | null;
  model_version?: string | null;
  records?: unknown[];
}

/** `GET /api/v1/audit/verify` (X-06). */
export interface AuditVerify { ok: boolean; broken_id?: string | null; checked?: number }

/** `POST /api/v1/demo/load` (J-02). */
export interface DemoLoad { project_id: string; mode: string; llm_mode: string; mode_label: string; replay?: { available?: boolean } }

/** `POST /api/v1/demo/upload` (J-03). */
export interface DemoUpload {
  document_id: string; filename: string; kind: string; pages?: number; flagged: number;
  suspicious: { page?: number | null; line?: number | null; reason?: string | null; text?: string | null;
    /** PDF points [x0, y0, x1, y1] of the flagged line, when the parser knows it. */
    bbox?: [number, number, number, number] | null }[];
}

export interface ProofMetric {
  set?: string; metric: string; label?: string; target?: number | string | null; lower_is_better?: boolean;
  first_run?: number | string | null; now?: number | string | null;
}

export interface ProofSuite { status?: string; tests?: number; passed?: number; failed?: number; skipped?: number; file?: string; seconds?: number }

/** `proof.json`, written by `scripts/eval_all.py` (E-05) and served by `GET /api/v1/proof`. */
export interface Proof {
  status: "not_generated" | "generated" | string;
  generated_on?: string | null;
  llm_mode?: string | null;
  note?: string | null;
  cost_per_run_usd?: number | null;
  seals?: Record<string, unknown>;
  blind_run?: unknown;
  metrics?: ProofMetric[];
  a5_method?: string | null;
  a5_beats_quote?: boolean | null;
  suites?: Record<string, ProofSuite>;
  recorded_run?: Record<string, unknown>;
  baseline_still_wins?: unknown[];
  how_we_test?: unknown[] | string;
}

/** Which data the screen is showing: a recorded replay of the demo, or the live rules-only engine (J-02). */
export type RunMode = "replay" | "live" | "off";

export function runModeOf(value: unknown): RunMode {
  return value === "replay" ? "replay" : value === "live" || value === "cloud" ? "live" : "off";
}

/* ---------------------------------------------------------------- operator console (/api/v1/admin, routes_admin.py) */
export interface AdminWho { name?: string | null; read_only?: boolean }
export interface AdminAuditRow { id: string; at: string; actor: string; action: string; target: string; before: unknown; after: unknown; reverted_by?: string | null }
export interface AdminAccessRow { at: string; path: string; outcome: string; ip: string; os: string; browser: string }
export interface AdminOverview {
  active_users_today: number; users: number; projects: number; runs_today: number; failed_runs_today: number; open_alerts: number;
  ask_questions: number; pending_decisions: number; llm_cost_usd: number; recent_changes: AdminAuditRow[];
}
export type AnalyticsGroup = "by_os" | "by_device" | "by_browser" | "by_country" | "by_city" | "by_actor" | "by_event";
export type AdminAnalytics = { events: number; users: number; live_now: number; geoip: string } & Partial<Record<AnalyticsGroup, Record<string, number>>>;
export interface ConductorStep { at: string; event: string; action: string; outcome: string }
export interface AdminHealth {
  database: unknown; storage: unknown; requests_last_hour: number; error_rate: number; p95_latency_ms?: number | null;
  failed_runs: { id: string; agent: string; subject: string; at: string }[]; recent_conductor_steps: ConductorStep[];
}
export interface DashAgent { code: string; name: string; mode: string; runs: number; failed: number; success_rate: number | null;
  avg_latency_ms: number | null; last_run: string | null; pending_handoffs: number }
export interface DashAlert { level: "bad" | "warn"; title: string; hint: string; page: string }
export interface AdminDashboard {
  generated_at: string; days: number;
  kpis: { projects: number; items: number; users: number; active_users_today: number; runs_today: number; failed_runs_today: number; open_alerts: number;
    pending_decisions: number; cost_month_usd: number; budget_usd: number; budget_state: string; avg_response_ms: number | null };
  series: { days: string[]; runs: number[]; failed_runs: number[]; cost_usd: number[]; tokens: number[]; llm_calls: number[]; requests: number[]; avg_ms: number[] };
  answers: { questions: number; outcomes: Record<"verified" | "partial" | "abstained" | "refused", number>;
    gates: { claims_kept: number; claims_removed: number; injection_refused: number; action_refused: number; output_refused: number } };
  agents: DashAgent[];
  health: { database: string; storage: unknown; scheduler: string; last_conductor_step: string | null; last_watch_event: string | null;
    outbox: { pending: number; failed: number; done: number; oldest_pending: string | null };
    llm: { mode: string; reachable: boolean; fallback_extractive: boolean; model_in_use: string | null; roles: { role: string; available: boolean }[] } };
  alerts: DashAlert[];
  activity: { id: string; at: string; actor: string; action: string; target: string }[];
}
export interface AdminAgent { code: string; name: string; mode: string; settings: Record<string, unknown> }
export interface ConfigSetting {
  key: string; type: string; default: unknown; category: string; description: string;
  min?: number | null; max?: number | null; options?: string[] | null; locked?: boolean;
}
export interface MlModelCard { name: string; version: string; passed_gate?: boolean; active?: boolean; metrics?: unknown; limitations?: string }
export interface StringOverride { key: string; english: string; default: string; override?: string | null }
export interface MessageTemplate { name: string; subject: string | null; body: string; variables: string[] }
export interface AdminUser { id: string; name: string; email: string; status: string; last_seen_at: string | null; created_at?: string | null; sign_ins?: number; last_sign_in?: string | null }
export interface AdminProject { id: string; name: string; owner: string; archived: boolean }
export interface LiveVisitor { user: string; email: string | null; path: string; at?: string; city: string | null; os: string | null; device: string | null; browser: string | null }
export interface PersonSummary {
  id: string; name: string; email: string | null; requests: number; last_seen: string;
  city: string | null; device: string | null; browser: string | null; top_paths: string[];
}
export interface PersonEvent { at: string; method: string; path: string; status: number }
export interface Announcement { id: string; text: string; tone: string; starts_at: string | null; ends_at: string | null; active: boolean }
