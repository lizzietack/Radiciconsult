"use client";
import Link from "next/link";
import { useState } from "react";
import { DECISION_CLS, decisionLabel } from "@/components/Decision";
import { Panel, Row } from "@/components/ui";
import { fmtPx } from "@/lib/instrument";
import { fmtTime } from "@/lib/time";
import type { MarketRow, MarketsOverview, Mt5Check } from "@/lib/types";
import { useApi } from "@/lib/useApi";

async function send(method: "POST" | "PUT", path: string, body?: unknown): Promise<{ ok: boolean; msg: string }> {
  try {
    const res = await fetch(`/api/hq/${path}`, {
      method,
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body ?? {}),
    });
    const j = await res.json().catch(() => ({}));
    return { ok: res.ok, msg: res.ok ? "" : String(j.detail ?? j.error ?? `HTTP ${res.status}`) };
  } catch (e) {
    return { ok: false, msg: e instanceof Error ? e.message : String(e) };
  }
}

const FRESH_CLS: Record<string, string> = { fresh: "text-bull", market_closed: "text-slate-400", stale: "text-gold-400", missing: "text-bear" };

function MarketLine({ m, reload }: { m: MarketRow; reload: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const act = async (what: string, method: "POST" | "PUT", path: string, body?: unknown, done?: string) => {
    setBusy(what);
    const r = await send(method, path, body);
    setNote(r.ok ? done ?? null : r.msg);
    setBusy(null);
    reload();
  };
  const fresh = m.h1?.freshness.status;
  const href = m.symbol === "XAUUSD" ? "/consensus" : `/consensus?symbol=${m.symbol}`;
  return (
    <tr data-testid={`market-${m.symbol}`} className="align-top">
      <td>
        <span className="font-mono text-slate-100">{m.symbol}</span>
        <span className="block text-xs text-slate-500">{m.display_name}</span>
      </td>
      <td className="text-xs text-slate-400">{m.source}</td>
      <td>
        {m.always_on ? <span className="text-xs text-slate-400">always on</span> : (
          <label className="flex items-center gap-2">
            <input type="checkbox" aria-label={`Show ${m.symbol}`} checked={m.enabled} disabled={busy !== null}
              onChange={(e) => act("toggle", "PUT", `markets/${m.symbol}`, { enabled: e.target.checked },
                e.target.checked ? "switched on: fetching its prices…" : undefined)} />
            <span className="text-xs">{m.enabled ? "on" : "off"}</span>
          </label>
        )}
      </td>
      <td className="text-right font-mono">
        {m.quote ? fmtPx(m.symbol, (m.quote.bid + m.quote.ask) / 2) : "—"}
        {m.change && <span className={`block text-xs ${m.change.change_pct >= 0 ? "text-bull" : "text-bear"}`}>{m.change.change_pct >= 0 ? "+" : ""}{m.change.change_pct.toFixed(2)}%</span>}
      </td>
      <td className={`text-xs ${FRESH_CLS[fresh ?? ""] ?? "text-slate-500"}`}>{m.enabled ? (fresh ? `H1 ${fresh.replace("_", " ")} (${m.h1?.bars ?? 0})` : "—") : ""}</td>
      <td className="text-xs">
        {m.running ? <span className="text-gold-400">analysing…</span> : m.latest_decision ? (
          <Link href={href} className="hover:underline">
            <span className={DECISION_CLS[m.latest_decision.decision] ?? ""}>{decisionLabel(m.latest_decision.decision)}</span>
            <span className="block text-slate-500">{fmtTime(m.latest_decision.at)}</span>
          </Link>
        ) : <span className="text-slate-500">no decision yet</span>}
      </td>
      <td className="whitespace-nowrap text-right">
        {m.enabled && !m.always_on && (
          <span className="inline-flex gap-2">
            <button type="button" className="btn" disabled={busy !== null || m.running}
              onClick={() => act("run", "POST", `markets/${m.symbol}/analyse`, undefined, "analysis started: takes several minutes")}>
              {busy === "run" ? "Starting…" : "Run analysis"}
            </button>
            <button type="button" className="btn-ghost" disabled={busy !== null}
              onClick={() => act("refresh", "POST", `markets/${m.symbol}/refresh`, undefined, "fetching prices…")}>Refresh</button>
          </span>
        )}
        {note && <span className="mt-1 block max-w-[16rem] whitespace-normal text-left text-xs text-slate-400" role="status">{note}</span>}
      </td>
    </tr>
  );
}

function Mt5Panel({ configured }: { configured: boolean }) {
  const [res, setRes] = useState<Mt5Check | null>(null);
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setBusy(true);
    try {
      const r = await fetch("/api/hq/markets/mt5/check", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
      setRes((await r.json()) as Mt5Check);
    } catch (e) {
      setRes({ reachable: false, error: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };
  const h = res?.health;
  const missing = Object.entries(res?.symbols ?? {}).filter(([, v]) => !v).map(([k]) => k);
  return (
    <Panel title="MT5 bridge (forex prices)" testId="panel-mt5"
      actions={<button type="button" className="btn" disabled={busy} onClick={check}>{busy ? "Checking…" : "Check bridge"}</button>}>
      <p className="text-xs text-slate-400">
        Forex prices come from your MetaTrader 5 terminal through a small read-only program on your PC
        (<span className="font-mono">scripts\mt5-bridge.ps1</span>). It never places orders, and your MT5 login stays in MT5.
      </p>
      <Row k="bridge token" v={configured ? "set" : <span className="text-gold-400">not set: run the bridge script once, then restart the HQ</span>} />
      {res && (res.reachable && h ? (
        <div data-testid="mt5-result">
          <Row k="terminal" v={h.connected ? <span className="text-bull">connected</span> : <span className="text-bear">not connected to the broker</span>} />
          <Row k="account" v={`${h.company ?? "—"} · ${h.server ?? "—"} (${h.account_type ?? "unknown"})`} />
          <Row k="server clock" v={h.clock.mode === "unknown" ? <span className="text-gold-400">not known yet (needs a fresh tick while forex is open)</span> : `UTC${h.clock.offset_hours >= 0 ? "+" : ""}${h.clock.offset_hours} (${h.clock.mode === "ny_close" ? "New York close, follows daylight saving" : "fixed"})`} />
          {h.account_type === "real" && <p className="text-xs text-gold-400">This is a real-money account. The HQ only reads prices from it, but a demo account is recommended.</p>}
          {missing.length > 0 && <p className="text-xs text-gold-400">Not found at this broker: {missing.join(", ")}. Set MT5_SYMBOLS in .env if they use other names.</p>}
        </div>
      ) : <p className="text-sm text-bear" data-testid="mt5-result">Bridge not reachable: {res.error}</p>)}
    </Panel>
  );
}

/** Switch markets on, see their latest decision, and start an analysis for one. */
export function MarketSwitchboard() {
  const m = useApi<MarketsOverview>("markets", 30_000);
  if (!m.data) return <Panel title="Markets" testId="panel-markets"><p className="text-slate-500">{m.loading ? "Loading…" : `Unavailable (${m.error})`}</p></Panel>;
  const mt5 = m.data.providers.mt5;
  return (
    <>
      <Panel title="Markets" testId="panel-markets">
        <p className="mb-2 text-xs text-slate-400">
          Switch a market on to fetch its prices every few minutes and show it across the dashboard (pick it with the Market
          selector on the Analysts, Debate, Consensus and Paper pages). Gold is analysed on its schedule; the others only when
          you press Run analysis, one run at a time.
        </p>
        <div className="tbl-scroll">
          <table className="tbl text-[13px]">
            <thead>
              <tr><th>Market</th><th>Prices from</th><th>Show</th><th className="text-right">Price</th><th>Data</th><th>Latest decision</th><th /></tr>
            </thead>
            <tbody>
              {m.data.markets.map((row) => <MarketLine key={row.symbol} m={row} reload={m.reload} />)}
            </tbody>
          </table>
        </div>
        <p className="mt-1 text-xs text-slate-500">Crypto prices are Binance USDT prices (a dollar stablecoin, normally within a fraction of a percent of USD).</p>
      </Panel>
      <Mt5Panel configured={Boolean(mt5?.configured)} />
    </>
  );
}
