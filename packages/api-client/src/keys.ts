/** Query-key factory: one place so web + app + admin invalidate caches consistently. */
export const qk = {
  units: (state: string, level: string) => ["units", state, level] as const,
  choropleth: (metric: string, level: string, state: string, period?: string) =>
    ["choropleth", metric, level, state, period ?? "latest"] as const,
  scorecard: (unitId: string) => ["scorecard", unitId] as const,
  stories: (state: string) => ["stories", state] as const,
  story: (id: string) => ["story", id] as const,
  admin: {
    me: ["admin", "me"] as const,
    queue: (maxConfidence?: number) => ["admin", "queue", maxConfidence ?? "all"] as const,
    analysis: (id: string) => ["admin", "analysis", id] as const,
    stories: (status: string) => ["admin", "stories", status] as const,
    llm: ["admin", "llm"] as const,
    openrouter: (q: string, freeOnly: boolean) => ["admin", "openrouter", q, freeOnly] as const,
    claude: ["admin", "claude"] as const,
    ollamaModels: (nodeId: string) => ["admin", "ollama-models", nodeId] as const,
    health: ["admin", "health"] as const,
  },
};
