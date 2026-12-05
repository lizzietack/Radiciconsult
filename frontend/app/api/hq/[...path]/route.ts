import { NextRequest } from "next/server";

/**
 * Server-side proxy so browser components can reach the backend without ever seeing the API key.
 * GET is forwarded for an allowlist of read paths. The only writes are the dashboard's own settings
 * (alert rules, Telegram delivery, marking alerts read, the runtime settings on the Settings page, starting a backtest, switching markets on and starting their analysis): an explicit allowlist of path + method, from the same origin only.
 */
export const dynamic = "force-dynamic";

const BASE = process.env.BACKEND_INTERNAL_URL ?? "http://backend:8000";
const KEY = process.env.BACKEND_API_KEY ?? "";
const ALLOWED = [/^market\/(instruments|timeframes|quotes|macro)$/, /^market\/candles\/[A-Z]{6}$/,
  /^market\/summary\/[A-Z]{6}$/, /^market\/snapshots\/[A-Z]{6}\/latest$/, /^news$/, /^calendar$/, /^providers$/,
  /^judge\/[A-Z]{6}\/latest$/, /^analysis\/[A-Z]{6}\/(latest|monitor)$/, /^analysis\/runs\/[0-9a-f-]{36}$/, /^llm\/(models|usage)$/,
  /^consensus\/[A-Z]{6}\/(latest|history)$/, /^consensus\/verify\/[0-9a-f-]{36}$/,
  /^paper\/(account|positions|orders|performance)$/, /^predictions\/[A-Z]{6}\/accuracy$/, /^alerts$/, /^alerts\/rules$/, /^alerts\/channels\/telegram$/, /^settings$/,
  /^backtests$/, /^backtests\/[0-9a-f-]{36}$/, /^markets$/];
const WRITES: Record<string, RegExp[]> = {
  POST: [/^alerts\/read$/, /^alerts\/channels\/telegram\/(test|chats)$/, /^backtests$/, /^backtests\/history$/,
    /^markets\/[A-Z]{6}\/(refresh|analyse)$/, /^markets\/mt5\/check$/],
  PUT: [/^alerts\/rules\/[a-z_]{1,32}$/, /^alerts\/channels\/telegram$/, /^settings\/[a-z_]{1,64}$/, /^markets\/[A-Z]{6}$/],
};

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

/** Browsers send Origin on POST/PUT; a request from another site (or with none) is refused. */
function sameOrigin(req: NextRequest): boolean {
  const origin = req.headers.get("origin");
  if (!origin) return false;
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

async function write(method: "POST" | "PUT", req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const p = path.join("/");
  if (!WRITES[method].some((re) => re.test(p))) return Response.json({ error: "method not allowed" }, { status: 405 });
  if (!sameOrigin(req)) return Response.json({ error: "cross-origin request refused" }, { status: 403 });
  const body = await req.text();
  if (body.length > 4096) return Response.json({ error: "body too large" }, { status: 413 });
  try {
    const res = await fetch(`${BASE}/api/v1/${p}`, {
      method,
      headers: { "X-API-Key": KEY, "content-type": "application/json" },
      body: body || "{}",
      cache: "no-store",
      signal: AbortSignal.timeout(25_000), // a Telegram test makes two calls of up to 10 s
    });
    return new Response(await res.text(), {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return Response.json({ error: "backend unreachable" }, { status: 502 });
  }
}

export const POST = (req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) => write("POST", req, ctx);
export const PUT = (req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) => write("PUT", req, ctx);
