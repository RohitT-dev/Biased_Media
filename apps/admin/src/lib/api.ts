import { createApiClient } from "@nazariya/api-client";

import { supabase } from "./supabase";

/** Admin API client: every call carries the editor's Supabase access token; the API checks the role. */
export const api = createApiClient({
  baseUrl: process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000",
  getToken: async () => (await supabase().auth.getSession()).data.session?.access_token ?? null,
  fetchInit: { cache: "no-store" },
});
