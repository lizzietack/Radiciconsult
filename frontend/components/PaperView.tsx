"use client";
import { DECISION_CLS, decisionLabel } from "@/components/Decision";
import { Panel, Row } from "@/components/ui";
import { fmtTime } from "@/lib/time";
import type { PaperAccount, PaperOrder, PaperPosition } from "@/lib/types";
import { EXIT_LABEL, pnlCls, px, usd } from "@/lib/paper";
import { useApi } from "@/lib/useApi";

/** Open position with its live (simulated) floating P&L. Used on this page and on the Overview. */
export function OpenPosition({ p, compact = false }: { p: PaperPosition | null; compact?: boolean }) {
  if (!p) return <p className="text-slate-500">No open paper position.</p>;
  return (
    <div data-testid="open-position">
      <Row k="position" v={<span className={p.side === "long" ? "text-bull" : "text-bear"}>{p.side === "long" ? "▲ LONG" : "▼ SHORT"} {p.qty.toFixed(2)} oz {p.instrument}</span>} />
      <Row k="entry (filled)" v={`${px(p.entry_price)} · ${fmtTime(p.opened_at)}`} />
      <Row k="stop / target" v={`${px(p.stop)} / ${px(p.target)}`} />
      <Row k="floating P&L" v={<span className={pnlCls(p.floating_pnl)}>{p.floating_pnl == null ? "no current price" : usd(p.floating_pnl, true)}</span>} />
      {!compact && (
        <>
          <Row k="marked at" v={p.mark ? `${px(p.mark.price)} (${p.mark.source.replace("_", " ")}) · ${fmtTime(p.mark.at)}` : "—"} />
          <Row k="risk if stopped" v={usd(p.risk_usd)} />
          <Row k="reward:risk planned / at fill" v={`${p.planned_rr ?? "—"} / ${p.rr_at_fill ?? "—"}`} />
          <Row k="closes by (time limit)" v={fmtTime(p.max_hold_until)} />
        </>
      )}
    </div>
  );
}

function OrderStatus({ o }: { o: PaperOrder }) {
  const cls = { filled: "text-bull", pending: "text-gold-400", rejected: "text-bear", cancelled: "text-slate-400" }[o.status];
  return <span className={cls}>{o.status}</span>;
}

export function PaperView() {
  const acct = useApi<PaperAccount>("paper/account", 30_000);
  const orders = useApi<PaperOrder[]>("paper/orders?limit=100", 30_000);
  const closed = useApi<PaperPosition[]>("paper/positions?status=closed&limit=100", 60_000);
  if (!acct.data) return <Panel title="Paper account"><p className="text-slate-500">{acct.loading ? "Loading…" : `Unavailable (${acct.error})`}</p></Panel>;
  const { account: a, open_position, mark, assumptions: as, enabled } = acct.data;

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-400">
        A simulated account. It acts only on decisions the Consensus Centre <strong>approved</strong>, fills them on stored prices with
        spread, slippage and delay, and never sends anything to a broker. The AI recommendations themselves stay in the Consensus Centre;
        this page shows what the simulated account actually did.
      </p>
      {!enabled && <p className="rounded border border-gold-500/40 bg-gold-500/10 p-2 text-sm text-gold-400">Paper trading is switched off (PAPER_TRADING_ENABLED=false).</p>}
      <div className="grid gap-4 md:grid-cols-2">
        <Panel title="Account" testId="paper-account">
          <Row k="starting balance" v={usd(a.starting_balance)} />
          <Row k="balance (closed trades)" v={usd(a.balance)} />
          <Row k="floating P&L" v={<span className={pnlCls(a.floating_pnl)}>{usd(a.floating_pnl, true)}</span>} />
          <Row k="equity" v={usd(a.equity)} />
          <Row k="return" v={<span className={pnlCls(a.return_pct)}>{a.return_pct > 0 ? "+" : ""}{a.return_pct.toFixed(2)}%</span>} />
          <Row k="last price" v={mark ? `${px(mark.price)} · ${fmtTime(mark.at)}` : "none stored"} />
          <p className="mt-1 text-xs text-slate-500">Account opened {fmtTime(a.created_at)}; decisions made before then are not traded.</p>
        </Panel>
        <Panel title="Open position" testId="paper-open">
          <OpenPosition p={open_position} />
        </Panel>
      </div>

      <Panel title="Orders" testId="paper-orders">
        {orders.data?.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr className="[&>th]:whitespace-nowrap [&>th]:pr-3"><th className="py-1">Sent</th><th>Decision</th><th>Order</th><th>Status</th><th>Filled</th><th>Price</th><th>Qty</th><th>Spread + slip</th><th>Reason</th></tr>
              </thead>
              <tbody className="text-slate-300 [&_td]:pr-3 [&_td:not(:last-child)]:whitespace-nowrap">
                {orders.data.map((o) => (
                  <tr key={o.id} className="border-t border-ink-700 align-top">
                    <td className="py-1 font-mono">{fmtTime(o.requested_at)}</td>
                    <td className={DECISION_CLS[o.decision ?? ""] ?? ""}>{o.purpose === "close" ? "—" : decisionLabel(o.decision)}</td>
                    <td>{o.side} to {o.purpose}</td>
                    <td><OrderStatus o={o} /></td>
                    <td className="font-mono">{o.filled_at ? fmtTime(o.filled_at) : "—"}</td>
                    <td className="font-mono">{px(o.fill_price)}{o.price_source ? <span className="text-slate-500"> ({o.price_source.replace("_", " ")})</span> : null}</td>
                    <td className="font-mono">{o.qty == null ? "—" : o.qty.toFixed(2)}</td>
                    <td className="font-mono">{o.spread_cost == null ? "—" : `${px(o.spread_cost)} + ${px(o.slippage)}`}</td>
                    <td className="text-slate-400">{o.reason ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1 text-xs text-slate-500">Spread and slippage are per ounce. A refused or expired order keeps its reason; nothing is deleted.</p>
          </div>
        ) : <p className="text-slate-500">{orders.error ? `Unavailable (${orders.error})` : "No orders yet. An order is created only when the team approves a BUY or SELL."}</p>}
      </Panel>

      <Panel title="Closed trades" testId="paper-closed">
        {closed.data?.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-slate-500">
                <tr className="[&>th]:whitespace-nowrap [&>th]:pr-3"><th className="py-1">Closed</th><th>Side</th><th>Qty</th><th>Entry</th><th>Exit</th><th>Why</th><th>Gross</th><th>Costs</th><th>Net</th><th>R</th></tr>
              </thead>
              <tbody className="text-slate-300 [&_td]:whitespace-nowrap [&_td]:pr-3">
                {closed.data.map((p) => (
                  <tr key={p.id} className="border-t border-ink-700">
                    <td className="py-1 font-mono">{fmtTime(p.closed_at)}</td>
                    <td className={p.side === "long" ? "text-bull" : "text-bear"}>{p.side}</td>
                    <td className="font-mono">{p.qty.toFixed(2)}</td>
                    <td className="font-mono">{px(p.entry_price)}</td>
                    <td className="font-mono">{px(p.exit_price)}</td>
                    <td>{EXIT_LABEL[p.exit_reason ?? ""] ?? p.exit_reason}</td>
                    <td className="font-mono">{usd(p.gross_pnl, true)}</td>
                    <td className="font-mono" title="spread and slippage + commission + swap">{usd((p.execution_cost ?? 0) + (p.commission ?? 0) + (p.swap ?? 0))}</td>
                    <td className={`font-mono ${pnlCls(p.net_pnl)}`}>{usd(p.net_pnl, true)}</td>
                    <td className="font-mono">{p.r_multiple == null ? "—" : p.r_multiple.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1 text-xs text-slate-500">Gross is mid-price to mid-price; net is after every cost. R is net P&L divided by the amount at risk at entry.</p>
          </div>
        ) : <p className="text-slate-500">{closed.error ? `Unavailable (${closed.error})` : "No closed trades yet."}</p>}
      </Panel>

      <Panel title="Simulation assumptions" testId="paper-assumptions">
        <div className="grid gap-x-8 md:grid-cols-2">
          <Row k="spread (when the source has no bid/ask)" v={`$${as.spread_usd}/oz`} />
          <Row k="slippage per fill (market and stop orders)" v={`$${as.slippage_usd}/oz`} />
          <Row k="commission" v={`$${as.commission_per_oz}/oz per side`} />
          <Row k="swap long / short" v={`$${as.swap_long_per_oz_night} / $${as.swap_short_per_oz_night} per oz per night`} />
          <Row k="order delay" v={`${as.latency_seconds} s`} />
          <Row k="target needs trading through by" v={`$${as.tp_trade_through_usd}`} />
          <Row k="risk per trade" v={`${as.risk_per_trade_pct}% of balance`} />
          <Row k="max leverage" v={`${as.max_leverage}×`} />
          <Row k="decision too old after" v={`${as.signal_max_age_minutes} min`} />
          <Row k="unfilled order expires after" v={`${as.order_ttl_minutes} min`} />
          <Row k="max holding time" v={`the decision's horizon (else ${as.max_hold_hours} h)`} />
          <Row k="partial fills" v={String(as.partial_fills)} />
        </div>
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-slate-500">
          <li>An order fills at the first price stored after it was sent plus the delay, never at a price the market only touched before.</li>
          <li>Stops are stop-market orders: if the market opens beyond the stop, the fill is that opening price, not the stop.</li>
          <li>If one bar reaches both the stop and the target, the stop is assumed.</li>
          <li>Financing is charged at each 17:00 New York rollover; Wednesday counts three nights.</li>
        </ul>
      </Panel>
      <p className="text-xs text-slate-500">Simulated results only. Not financial advice.</p>
    </div>
  );
}
