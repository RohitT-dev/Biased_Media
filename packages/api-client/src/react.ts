/** TanStack Query hooks shared by the website and admin (and later the native app). */
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import type { ApiClient } from "./client.ts";
import { qk } from "./keys.ts";

export function useChoropleth(api: ApiClient, metric: string | null, level: "district" | "ac", state = "UP") {
  return useQuery({
    queryKey: qk.choropleth(metric ?? "none", level, state),
    queryFn: () => api.public.choropleth(metric!, level, state),
    enabled: Boolean(metric),
    staleTime: 60 * 60 * 1000,
  });
}

export function useScorecard(api: ApiClient, unitId: string | null) {
  return useQuery({
    queryKey: qk.scorecard(unitId ?? "none"),
    queryFn: () => api.public.scorecard(unitId!),
    enabled: Boolean(unitId),
    staleTime: 60 * 60 * 1000,
  });
}

export function useStories(api: ApiClient, state = "UP") {
  return useInfiniteQuery({
    queryKey: qk.stories(state),
    queryFn: ({ pageParam }) => api.public.stories(state, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    staleTime: 5 * 60 * 1000,
  });
}

export function useUnits(api: ApiClient, state: string, level: "district" | "ac") {
  return useQuery({
    queryKey: qk.units(state, level),
    queryFn: () => api.public.units(state, level),
    staleTime: 24 * 60 * 60 * 1000,
  });
}
