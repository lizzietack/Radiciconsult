import { NextRequest } from "next/server";

/**
 * Read-only server-side proxy so browser components can fetch backend data without ever seeing the
 * API key. Only GET, and only an allowlist of read paths, is forwarded.
 */
export const dynamic = "force-dynamic";

const BASE = process.env.BACKEND_INTERNAL_URL ?? "http://backend:8000";
const KEY = process.env.BACKEND_API_KEY ?? "";
const ALLOWED = [/^market\/(instruments|timeframes|quotes|macro)$/, /^market\/candles\/[A-Z]{6}$/,
  /^market\/summary\/[A-Z]{6}$/, /^market\/snapshots\/[A-Z]{6}\/latest$/, /^news$/, /^calendar$/, /^providers$/,
  /^judge\/[A-Z]{6}\/latest$/, /^analysis\/[A-Z]{6}\/(latest|monitor)$/, /^analysis\/runs\/[0-9a-f-]{36}$/, /^llm\/(models|usage)$/,
  /^consensus\/[A-Z]{6}\/(latest|history)$/, /^consensus\/verify\/[0-9a-f-]{36}$/,
  /^paper\/(account|positions|orders|performance)$/, /^predictions\/[A-Z]{6}\/accuracy$/];

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const p = path.join("/");
  if (!ALLOWED.some((re) => re.test(p))) return Response.json({ error: "not allowed" }, { status: 404 });
  try {
    const res = await fetch(`${BASE}/api/v1/${p}${req.nextUrl.search}`, {
      headers: { "X-API-Key": KEY },
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    return new Response(await res.text(), {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return Response.json({ error: "backend unreachable" }, { status: 502 });
  }
}
