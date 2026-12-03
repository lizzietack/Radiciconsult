import "server-only";

/**
 * Server-side backend client. The API key is read from the frontend *server* environment and
 * is never shipped to the browser (no NEXT_PUBLIC_ prefix, and this module is server-only).
 */
const BASE = process.env.BACKEND_INTERNAL_URL ?? "http://backend:8000";
const KEY = process.env.BACKEND_API_KEY ?? "";

export type Result<T> = { ok: true; data: T } | { ok: false; error: string };

export async function backendGet<T>(path: string, timeoutMs = 8000): Promise<Result<T>> {
  try {
    const res = await fetch(`${BASE}${path}`, {
      headers: { "X-API-Key": KEY },
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!res.ok) return { ok: false, error: `HTTP ${res.status}` };
    return { ok: true, data: (await res.json()) as T };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) };
  }
}
