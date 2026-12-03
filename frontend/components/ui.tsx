export function Panel({ title, children, testId }: { title: string; children: React.ReactNode; testId?: string }) {
  return (
    <section data-testid={testId} className="rounded-md border border-ink-700 bg-ink-900">
      <h2 className="border-b border-ink-700 px-4 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
        {title}
      </h2>
      <div className="p-4 text-sm">{children}</div>
    </section>
  );
}

export function Status({ ok, label }: { ok: boolean | null; label: string }) {
  const cls = ok === null ? "bg-slate-500" : ok ? "bg-bull" : "bg-bear";
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`h-2 w-2 rounded-full ${cls}`} aria-hidden />
      <span>{label}</span>
    </span>
  );
}

export function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-1">
      <span className="text-slate-500">{k}</span>
      <span className="text-right font-mono text-slate-200">{v}</span>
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
