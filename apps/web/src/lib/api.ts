import { createApiClient } from "@nazariya/api-client";

export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

/** Server-side client: responses cached by Next.js and refreshed on publish via /api/revalidate. */
export function serverApi(revalidateSeconds = 300) {
  return createApiClient({ baseUrl: API_BASE_URL, fetchInit: { next: { revalidate: revalidateSeconds } } });
}

/** Browser client (map interactions, location lookup). */
export const browserApi = createApiClient({ baseUrl: API_BASE_URL });

/** Server components render something useful even when the API is down (home box offline). */
export async function safe<T>(p: Promise<T>, fallback: T): Promise<T> {
  try {
    return await p;
  } catch {
    return fallback;
  }
}
