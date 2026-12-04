"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { SEVERITY_CLS, SEVERITY_ICON, send } from "@/lib/alerts";
import { fmtTime } from "@/lib/time";
import type { AlertFeed } from "@/lib/types";
import { useApi } from "@/lib/useApi";

/** Header bell: unread count and the latest alerts. */
export function AlertBell() {
  const feed = useApi<AlertFeed>("alerts?limit=8", 30_000);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const unread = feed.data?.unread ?? 0;

  async function markRead() {
    await send("alerts/read", "POST", {}).catch(() => undefined);
    feed.reload();
  }

  return (
    <div ref={box} className="relative" data-testid="alert-bell">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-label={unread ? `Alerts, ${unread} unread` : "Alerts"}
        className="relative flex h-8 w-8 items-center justify-center rounded text-slate-300 hover:bg-ink-800"
      >
        <svg viewBox="0 0 24 24" className="h-[18px] w-[18px]" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
          <path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15L6 16Z" strokeLinejoin="round" />
          <path d="M10 20a2 2 0 0 0 4 0" />
        </svg>
        {unread > 0 && (
          <span data-testid="alert-count" className="absolute -right-0.5 -top-0.5 min-w-[18px] rounded-full bg-bear px-1 text-center font-mono text-[10px] leading-[18px] text-white">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>
      {open && (
        <div data-testid="alert-dropdown" className="absolute right-0 z-20 mt-2 w-[min(24rem,calc(100vw-2rem))] rounded-md border border-ink-700 bg-ink-900 shadow-xl">
          <div className="flex items-center justify-between border-b border-ink-700 px-3 py-2 text-xs">
            <span className="font-semibold uppercase tracking-wider text-slate-400">Alerts</span>
            {unread > 0 && <button type="button" onClick={markRead} className="text-gold-400 hover:underline">Mark all read</button>}
          </div>
          <ul className="max-h-[60vh] overflow-y-auto">
            {feed.data?.items.length ? (
              feed.data.items.map((a) => (
                <li key={a.id} className="border-b border-ink-800 px-3 py-2 text-sm last:border-0">
                  <Link href={a.link ?? "/alerts"} onClick={() => setOpen(false)} className="flex gap-2 hover:opacity-90">
                    <span className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border text-[10px] font-bold ${SEVERITY_CLS[a.severity]}`} aria-label={a.severity}>
                      {SEVERITY_ICON[a.severity]}
                    </span>
                    <span className="min-w-0">
                      <span className={`block ${a.unread ? "text-white" : "text-slate-400"}`}>{a.title}</span>
                      <span className="block text-[11px] text-slate-500">{a.rule_label} · {fmtTime(a.occurred_at)}</span>
                    </span>
                    {a.unread && <span className="ml-auto mt-1.5 h-2 w-2 shrink-0 rounded-full bg-gold-500" aria-label="unread" />}
                  </Link>
                </li>
              ))
            ) : (
              <li className="px-3 py-4 text-sm text-slate-500">{feed.error ? `Unavailable (${feed.error})` : "No alerts yet."}</li>
            )}
          </ul>
          <Link href="/alerts" onClick={() => setOpen(false)} className="block border-t border-ink-700 px-3 py-2 text-center text-xs text-gold-400 hover:bg-ink-850">
            All alerts and rule settings →
          </Link>
        </div>
      )}
    </div>
  );
}
