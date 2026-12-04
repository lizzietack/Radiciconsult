import type { ReactNode } from "react";

/** Page title and one-paragraph description, with optional controls on the right. */
export function PageHeader({ title, children, actions, testId }: { title: string; children?: ReactNode; actions?: ReactNode; testId?: string }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 pb-1" data-testid={testId}>
      <div className="min-w-0 max-w-4xl">
        <h1 className="text-xl font-semibold tracking-tight text-white">{title}</h1>
        {children && <div className="mt-1 text-[13px] leading-relaxed text-slate-400">{children}</div>}
      </div>
      {actions}
    </div>
  );
}

export function Panel({ title, children, testId, actions, className = "" }: { title: string; children: ReactNode; testId?: string; actions?: ReactNode; className?: string }) {
  return (
    <section data-testid={testId} className={`min-w-0 rounded-lg border border-ink-700 bg-ink-900 ${className}`}>
      <div className="flex min-h-10 items-center justify-between gap-3 border-b border-ink-700 px-4 py-2">
        <h2 className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-400">{title}</h2>
        {actions}
      </div>
      <div className="p-4 text-[13px]">{children}</div>
    </section>
  );
}

/** A headline figure. `tone` colours the value; pass an arrow or word too, never colour alone. */
export function Kpi({ label, value, sub, tone = "", href, testId }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string; href?: string; testId?: string }) {
  const body = (
    <>
      <div className="text-[11px] font-medium uppercase tracking-[0.08em] text-slate-500">{label}</div>
      <div className={`mt-1 truncate font-mono text-xl font-medium ${tone || "text-white"}`}>{value}</div>
      {sub && <div className="mt-0.5 truncate text-xs text-slate-400">{sub}</div>}
    </>
  );
  const cls = "block min-w-0 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3";
  return href ? (
    <a href={href} data-testid={testId} className={`${cls} transition-colors hover:border-ink-600 hover:bg-ink-850`}>{body}</a>
  ) : (
    <div data-testid={testId} className={cls}>{body}</div>
  );
}

export function Status({ ok, label }: { ok: boolean | null; label: string }) {
  const cls = ok === null ? "bg-slate-500" : ok ? "bg-bull" : "bg-bear";
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`h-2 w-2 shrink-0 rounded-full ${cls}`} aria-hidden />
      <span>{label}</span>
    </span>
  );
}

export function Row({ k, v }: { k: string; v: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-ink-800/70 py-1.5 last:border-0">
      <span className="shrink-0 text-slate-400">{k}</span>
      <span className="min-w-0 break-words text-right font-mono text-slate-200">{v}</span>
    </div>
  );
}

export function Unavailable({ what }: { what: string }) {
  return (
    <p className="text-slate-500">
      {what} is not available yet. No placeholder or simulated values are shown.
    </p>
  );
}

/** Direction with a symbol, so it never depends on colour alone. */
export function Dir({ d, children }: { d: "up" | "down" | "flat" | string; children?: ReactNode }) {
  const up = d === "up" || d === "bullish" || d === "BULLISH" || d === "long";
  const down = d === "down" || d === "bearish" || d === "BEARISH" || d === "short";
  return (
    <span className={up ? "text-bull" : down ? "text-bear" : "text-slate-300"}>
      {up ? "▲" : down ? "▼" : "•"} {children ?? d}
    </span>
  );
}
