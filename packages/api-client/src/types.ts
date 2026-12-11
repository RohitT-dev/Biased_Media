/**
 * API types — mirror of services/nazariya_api/schemas.py.
 * `pnpm gen:api` (with the API running) writes the authoritative `schema.gen.ts` from OpenAPI; CI diffs the two
 * so backend changes that break the frontend fail the build.
 */

export type Verdict = "true" | "mostly_true" | "misleading" | "false" | "unverifiable";
export type RoutingMode = "quality" | "balanced" | "save_quota" | "local_only";
export type GeoLevel = "state" | "district" | "ac" | "pc";

export interface GeoUnit {
  id: string;
  level: GeoLevel;
  code: string;
  state_code: string;
  name_en: string;
  name_hi: string | null;
  slug: string;
  ac_no: number | null;
}

export interface LocateResult {
  state?: GeoUnit | null;
  district?: GeoUnit | null;
  ac?: GeoUnit | null;
  pc?: GeoUnit | null;
}

export interface MetricMeta {
  key: string;
  name_en: string;
  name_hi: string | null;
  unit: string | null;
  higher_is_better: boolean | null;
  source: string;
  source_url: string | null;
  govt_reported: boolean;
}

export interface Choropleth {
  metric: MetricMeta;
  level: string;
  period: string | null;
  values: Record<string, number>;
  breaks: number[];
  state_average: number | null;
}

export interface ScorecardMetric {
  metric: MetricMeta;
  period: string;
  value: number;
  state_average: number | null;
  national_average: number | null;
  comparison: "better" | "worse" | "similar" | "n/a";
}

export interface Representative {
  name_en: string;
  name_hi: string | null;
  house: string;
  party: string | null;
  party_abbreviation: string | null;
  criminal_cases: number | null;
  assets_inr: number | null;
  affidavit_url: string | null;
}

export interface StoryCard {
  id: string;
  title: string;
  summary: string | null;
  outlet_count: number;
  first_seen_at: string;
  last_seen_at: string;
}

export interface Scorecard {
  unit: GeoUnit;
  metrics: ScorecardMetric[];
  representatives: Representative[];
  stories: StoryCard[];
}

export interface StoryList {
  items: StoryCard[];
  next_cursor: string | null;
}

export interface Stance {
  party_slug: string;
  party_abbreviation: string | null;
  score: number;
  reasoning: string;
}

export interface Claim {
  id: string;
  text: string;
  type: string;
  verdict: Verdict;
  verdict_explanation: string | null;
}

export interface ArticleCoverage {
  id: string;
  outlet_slug: string | null;
  outlet_name: string | null;
  url: string;
  title: string | null;
  excerpt: string | null;
  published_at: string | null;
  lang: string | null;
  summary: string | null;
  stances: Stance[];
  propaganda_techniques: Record<string, number>;
  claims: Claim[];
}

export interface StoryDetail {
  story: StoryCard;
  coverage: ArticleCoverage[];
}

export interface Outlet {
  id: string;
  slug: string;
  name: string;
  domain: string;
  languages: string[];
}

export interface PushSubscribe {
  subscription: { endpoint: string; keys: { p256dh: string; auth: string } };
  topics: string[];
  lang: "en" | "hi";
}

// ------------------------------------------------------------------ admin

export interface Me {
  user_id: string;
  email: string | null;
  role: "reviewer" | "editor" | "data_admin" | "owner";
}

export interface ReviewItem {
  analysis_id: string;
  article_id: string;
  title: string | null;
  outlet: string | null;
  model: string;
  node_id: string | null;
  confidence: number | null;
  created_at: string;
  escalated: boolean;
}

export interface AdminStance {
  party_id: string;
  slug: string;
  abbreviation: string | null;
  score: number;
  reasoning: string;
  evidence: { quote: string; start: number; end: number }[];
}

export interface AdminSpan {
  id: string;
  technique: string;
  start_char: number;
  end_char: number;
  quote: string;
  explanation: string | null;
  accepted: boolean | null;
}

export type FactcheckStatus = "none" | "queued" | "running" | "awaiting_review" | "done" | "failed";

export interface ClaimEvidence {
  position: number | null;
  kind: "factcheck" | "stat" | "legal" | "web";
  title: string | null;
  snippet: string | null;
  source_url: string | null;
  rating: string | null;
  relevance: number | null;
}

export interface AdminClaim {
  id: string;
  text: string;
  type: string;
  checkworthiness: number | null;
  verdict: Verdict | null;
  verdict_explanation: string | null;
  status: "draft" | "approved" | "rejected" | "superseded";
  suggested_verdict: Verdict | null;
  suggested_explanation: string | null;
  suggested_confidence: number | null;
  factcheck_status: FactcheckStatus;
  factcheck_error: string | null;
  evidence: ClaimEvidence[];
}

export interface ClaimDecision {
  approve: boolean;
  verdict?: Verdict | null;
  explanation?: string | null;
}

export interface AnalysisDetail {
  analysis: {
    id: string;
    article_id: string;
    model: string;
    node_id: string | null;
    prompt_version: string;
    status: string;
    confidence: number | null;
    raw: Record<string, unknown> | null;
    created_at: string;
  };
  article: {
    id: string;
    url: string;
    title: string | null;
    body: string | null;
    lang: string | null;
    published_at: string | null;
    outlet: string | null;
  };
  stances: AdminStance[];
  spans: AdminSpan[];
  claims: AdminClaim[];
  alternatives: {
    id: string;
    stage: string;
    model: string;
    node_id: string | null;
    status: string;
    confidence: number | null;
    summary: string | null;
    created_at: string;
  }[];
}

export interface ReviewAction {
  action: "approve" | "reject";
  note?: string | null;
  stances?: { party_id: string; score: number; reasoning?: string | null }[];
  spans?: { span_id: string; accepted: boolean }[];
}

export interface AdminStory {
  id: string;
  title: string;
  neutral_title: string | null;
  outlet_count: number;
  last_seen_at: string;
  approved_articles: number;
}

export interface LlmNodeStatus {
  id: string;
  kind: string;
  healthy: boolean;
  enabled: boolean;
  privacy_ok: boolean;
  daily_request_quota: number | null;
  requests_today: number;
  latency_p50_ms: number | null;
  last_heartbeat_at: string | null;
  base_url: string;
  /** URL the router really uses (OLLAMA_NODES in .env overrides the saved one). */
  effective_url: string;
  url_from_env: boolean;
  notes: string | null;
}

/** An Ollama server on another machine in the LAN. */
export interface OllamaNodeUpsert {
  id: string;
  /** IP or hostname, optionally with port: 192.168.1.50 or 192.168.1.50:11434 */
  address: string;
  privacy_ok: boolean;
  enabled: boolean;
  notes?: string | null;
}

export interface OllamaModelInfo {
  name: string;
  size_bytes: number | null;
  parameter_size: string | null;
  quantization: string | null;
  family: string | null;
  is_embedding: boolean;
}

export interface OllamaServerInfo {
  base_url: string;
  version: string | null;
  latency_ms: number;
  models: OllamaModelInfo[];
}

export interface ModelRoute {
  id: string;
  stage: string;
  node_id: string;
  model: string;
  priority: number;
  params: Record<string, unknown>;
  is_paid: boolean;
  context_window: number | null;
  pinned: boolean;
  active: boolean;
  quality?: number | null;
}

export type RouteUpsert = Omit<ModelRoute, "id" | "quality">;

export interface LlmStatus {
  mode: RoutingMode;
  paid_cap_usd: number;
  paid_spent_today_usd: number;
  nodes: LlmNodeStatus[];
  routes: ModelRoute[];
}

export interface OpenRouterModel {
  id: string;
  name: string;
  context_length: number | null;
  prompt_price_per_mtok: number | null;
  completion_price_per_mtok: number | null;
  is_free: boolean;
}

export interface ClaudeModel {
  id: string;
  name: string;
  context_length: number | null;
  max_output_tokens: number | null;
  /** Known list price (USD per 1M tokens); null = unknown, enter it in the admin. */
  prompt_price_per_mtok: number | null;
  completion_price_per_mtok: number | null;
}

export interface LoaderRun {
  loader: string;
  started_at: string;
  finished_at: string | null;
  ok: boolean | null;
  rows_written: number | null;
  unmatched: string[];
  message: string | null;
  source: string | null;
}

export interface PipelineHealth {
  loader_runs: LoaderRun[];
  articles_by_status: Record<string, number>;
  failing_feeds: { url: string; consecutive_failures: number; last_error: string | null; last_ok_at: string | null }[];
  jobs_by_queue_status: Record<string, number>;
  llm_calls_today: Record<string, number>;
}
