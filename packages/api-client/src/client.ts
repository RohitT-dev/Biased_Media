import type * as T from "./types.ts";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    public detail: string,
  ) {
    super(`${status} ${code}: ${detail}`);
  }
}

export interface ClientOptions {
  baseUrl: string;
  /** Returns a Supabase access token for admin calls (omit on the public site). */
  getToken?: () => Promise<string | null> | string | null;
  /** Extra fetch options, e.g. `{ next: { revalidate: 300 } }` in Next.js server components. */
  fetchInit?: RequestInit & Record<string, unknown>;
}

type Query = Record<string, string | number | boolean | null | undefined>;

export function createApiClient(opts: ClientOptions) {
  const base = opts.baseUrl.replace(/\/$/, "");

  async function request<R>(method: string, path: string, query?: Query, body?: unknown, init?: RequestInit): Promise<R> {
    const url = new URL(base + path);
    for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined && v !== null) url.searchParams.set(k, String(v));
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const token = opts.getToken ? await opts.getToken() : null;
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(url, {
      ...opts.fetchInit,
      ...init,
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!res.ok) {
      let code = "http_error";
      let detail = res.statusText;
      try {
        const p = (await res.json()) as { code?: string; detail?: string };
        code = p.code ?? code;
        detail = p.detail ?? detail;
      } catch {
        /* non-JSON error body */
      }
      throw new ApiError(res.status, code, detail);
    }
    return (await res.json()) as R;
  }

  const get = <R>(path: string, query?: Query, init?: RequestInit) => request<R>("GET", path, query, undefined, init);

  return {
    request,
    public: {
      units: (state: string, level: "district" | "ac" | "pc" = "district") =>
        get<T.GeoUnit[]>(`/v1/public/geo/${state}/units`, { level }),
      unit: (id: string) => get<T.GeoUnit>(`/v1/public/geo/units/${id}`),
      locate: (lat: number, lng: number) => get<T.LocateResult>("/v1/public/geo/locate", { lat, lng }, { cache: "no-store" }),
      choropleth: (metric: string, level: "district" | "ac" = "district", state = "UP", period?: string) =>
        get<T.Choropleth>("/v1/public/map/choropleth", { metric, level, state, period }),
      scorecard: (unitId: string) => get<T.Scorecard>(`/v1/public/geo/units/${unitId}/scorecard`),
      stories: (state = "UP", cursor?: string, limit = 20) => get<T.StoryList>("/v1/public/stories", { state, cursor, limit }),
      story: (id: string) => get<T.StoryDetail>(`/v1/public/stories/${id}`),
      outlets: () => get<T.Outlet[]>("/v1/public/outlets"),
      vapidPublicKey: () => get<{ key: string }>("/v1/public/push/vapid-public-key", undefined, { cache: "no-store" }),
      pushSubscribe: (body: T.PushSubscribe) => request<{ topics: string[] }>("POST", "/v1/public/push/subscribe", undefined, body),
      pushUnsubscribe: (body: { endpoint: string; topics?: string[] }) =>
        request<{ status: string }>("POST", "/v1/public/push/unsubscribe", undefined, body),
    },
    admin: {
      me: () => get<T.Me>("/v1/admin/me"),
      reviewQueue: (limit = 25, maxConfidence?: number) =>
        get<T.ReviewItem[]>("/v1/admin/review-queue", { limit, max_confidence: maxConfidence }),
      analysis: (id: string) => get<T.AnalysisDetail>(`/v1/admin/analyses/${id}`),
      review: (id: string, action: T.ReviewAction) =>
        request<{ status: string; corrections: number }>("POST", `/v1/admin/analyses/${id}/review`, undefined, action),
      updateClaim: (id: string, body: { verdict?: T.Verdict | null; verdict_explanation?: string | null; status?: string }) =>
        request<{ status: string }>("PATCH", `/v1/admin/claims/${id}`, undefined, body),
      runFactcheck: (claimId: string) =>
        request<{ queued: boolean; job_id: number }>("POST", `/v1/admin/claims/${claimId}/factcheck`),
      decideClaim: (claimId: string, decision: T.ClaimDecision) =>
        request<{ status: string }>("POST", `/v1/admin/claims/${claimId}/decision`, undefined, decision),
      stories: (status: "open" | "published" | "hidden" = "open") => get<T.AdminStory[]>("/v1/admin/stories", { status }),
      publishStory: (id: string, neutralTitle?: string) =>
        request<{ status: string }>("POST", `/v1/admin/stories/${id}/publish`, undefined, { neutral_title: neutralTitle ?? null }),
      llmStatus: () => get<T.LlmStatus>("/v1/admin/llm/status"),
      setMode: (mode: T.RoutingMode, paidCapUsd?: number) =>
        request<{ mode: string }>("PUT", "/v1/admin/llm/mode", undefined, { mode, paid_cap_usd: paidCapUsd ?? null }),
      createRoute: (body: T.RouteUpsert) => request<T.ModelRoute>("POST", "/v1/admin/model-routes", undefined, body),
      updateRoute: (id: string, body: T.RouteUpsert) => request<T.ModelRoute>("PUT", `/v1/admin/model-routes/${id}`, undefined, body),
      run: (articleId: string, models: string[] = [], node?: string) =>
        request<{ queued: number; job_ids: number[] }>("POST", "/v1/admin/llm/run", undefined, {
          article_id: articleId,
          models,
          node: node ?? null,
        }),
      openRouterModels: (q?: string, freeOnly = false) =>
        get<T.OpenRouterModel[]>("/v1/admin/openrouter/models", { q, free_only: freeOnly }),
      claudeModels: () => get<T.ClaudeModel[]>("/v1/admin/anthropic/models"),
      probeOllama: (address: string) =>
        request<T.OllamaServerInfo>("POST", "/v1/admin/llm/ollama/probe", undefined, { address }),
      nodeOllamaModels: (nodeId: string) =>
        get<T.OllamaServerInfo>(`/v1/admin/llm/nodes/${encodeURIComponent(nodeId)}/ollama-models`),
      upsertOllamaNode: (body: T.OllamaNodeUpsert) =>
        request<T.LlmNodeStatus>("PUT", "/v1/admin/llm/nodes/ollama", undefined, body),
      setNodeEnabled: (nodeId: string, enabled: boolean) =>
        request<T.LlmNodeStatus>("PUT", `/v1/admin/llm/nodes/${encodeURIComponent(nodeId)}/enabled`, undefined, { enabled }),
      pipelineHealth: () => get<T.PipelineHealth>("/v1/admin/pipeline/health"),
    },
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
