"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { TelegramPanel } from "@/components/TelegramPanel";
import { PageHeader, Panel } from "@/components/ui";
import { SEVERITY_CLS, SEVERITY_ICON, send } from "@/lib/alerts";
import { fmtTime } from "@/lib/time";
import type { AlertFeed, AlertParam, AlertRule, AlertRules } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const TG_LABEL = { sent: "sent to Telegram", pending: "Telegram: sending", failed: "Telegram: retrying", gave_up: "Telegram: not sent" } as const;
const CHOICE_LABEL: Record<string, string> = { central_banks: "central banks", labour: "jobs" };

function Feed({ rules }: { rules: AlertRule[] }) {
  const [rule, setRule] = useState("");
  const feed = useApi<AlertFeed>(`alerts?limit=200${rule ? `&rule=${rule}` : ""}`, 30_000);
  async function markRead() {
    await send("alerts/read", "POST", {}).catch(() => undefined);
    feed.reload();
  }
  return (
    <Panel title="Alert history" testId="alerts-feed">
      <div className="mb-3 flex flex-wrap items-center gap-3 text-xs">
        <label className="flex items-center gap-2 text-slate-400">
          Show
          <select value={rule} onChange={(e) => setRule(e.target.value)} className="field">
            <option value="">all rules</option>
            {rules.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
          </select>
        </label>
        <span className="text-slate-500">{feed.data ? `${feed.data.unread} unread` : ""}</span>
        {!!feed.data?.unread && <button type="button" onClick={markRead} className="text-gold-400 hover:underline">Mark all read</button>}
      </div>
      {feed.data?.items.length ? (
        <ul className="space-y-2">
          {feed.data.items.map((a) => (
            <li key={a.id} className={`flex gap-3 rounded-md border p-3 ${a.unread ? "border-ink-600 bg-ink-850" : "border-ink-800"}`}>
              <span className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border text-[10px] font-bold ${SEVERITY_CLS[a.severity]}`} aria-label={a.severity}>
                {SEVERITY_ICON[a.severity]}
              </span>
              <div className="min-w-0 flex-1">
                <div className={a.unread ? "text-white" : "text-slate-300"}>{a.title}</div>
                {a.body && <div className="text-xs text-slate-400">{a.body}</div>}
                <div className="mt-0.5 text-[11px] text-slate-500">
                  {a.rule_label} · {a.severity} · happened {fmtTime(a.occurred_at)}
                  {a.link && <> · <Link href={a.link} className="text-gold-400 hover:underline">open</Link></>}
                  {typeof a.payload.url === "string" && <> · <a href={a.payload.url} target="_blank" rel="noopener noreferrer" className="text-gold-400 hover:underline">source</a></>}
                  {a.deliveries?.telegram && <> · <span className={a.deliveries.telegram === "sent" ? "text-bull" : a.deliveries.telegram === "gave_up" ? "text-bear" : ""}>{TG_LABEL[a.deliveries.telegram]}</span></>}
                </div>
              </div>
              {a.unread && <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-gold-500" aria-label="unread" />}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-slate-500">
          {feed.error ? `Unavailable (${feed.error})` : "No alerts yet. They appear here when a rule's condition is met in the stored data."}
        </p>
      )}
      <p className="mt-2 text-xs text-slate-500">Alerts are kept as a permanent record; marking them read only moves a bookmark.</p>
    </Panel>
  );
}

function ParamInput({ name, p, value, onChange }: { name: string; p: AlertParam; value: unknown; onChange: (v: unknown) => void }) {
  const id = `p-${name}`;
  if (p.kind === "bool")
    return (
      <label className="flex items-center gap-2 text-xs text-slate-300">
        <input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} /> {p.label}
      </label>
    );
  if (p.kind === "choice")
    return (
      <label htmlFor={id} className="flex items-center justify-between gap-2 text-xs text-slate-400">
        {p.label}
        <select id={id} value={String(value)} onChange={(e) => onChange(e.target.value)} className="field">
          {p.choices.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </label>
    );
  if (p.kind === "list") {
    const cur = Array.isArray(value) ? (value as string[]) : [];
    return (
      <fieldset className="text-xs text-slate-400">
        <legend>{p.label}</legend>
        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
          {p.choices.map((c) => (
            <label key={c} className="flex items-center gap-1 text-slate-300">
              <input type="checkbox" checked={cur.includes(c)} onChange={(e) => onChange(e.target.checked ? [...cur, c] : cur.filter((x) => x !== c))} />
              {CHOICE_LABEL[c] ?? c}
            </label>
          ))}
        </div>
      </fieldset>
    );
  }
  return (
    <label htmlFor={id} className="flex items-center justify-between gap-2 text-xs text-slate-400">
      {p.label}
      <input
        id={id}
        type="number"
        min={p.min ?? undefined}
        max={p.max ?? undefined}
        step={p.kind === "int" ? 1 : "any"}
        value={value == null ? "" : String(value)}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
        className="field w-24 text-right font-mono"
      />
    </label>
  );
}

function RuleCard({ rule, onSaved }: { rule: AlertRule; onSaved: () => void }) {
  const params = Object.entries(rule.params);
  const [draft, setDraft] = useState<Record<string, unknown>>(rule.settings);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setDraft(rule.settings), [rule.settings]);
  const dirty = params.some(([n]) => JSON.stringify(draft[n]) !== JSON.stringify(rule.settings[n]));

  async function save(patch: Record<string, unknown>) {
    setBusy(true);
    setMsg(null);
    try {
      await send(`alerts/rules/${rule.key}`, "PUT", patch);
      setMsg({ ok: true, text: "Saved." });
      onSaved();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-md border border-ink-700 bg-ink-850 p-3" data-testid={`rule-${rule.key}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-sm font-medium text-slate-200">{rule.label}</div>
          <div className="text-[11px] text-slate-500">usually {rule.severity}</div>
        </div>
        <label className="flex items-center gap-2 text-xs text-slate-400">
          <input type="checkbox" role="switch" aria-label={`${rule.label} on`} checked={rule.settings.enabled} disabled={busy} onChange={(e) => save({ enabled: e.target.checked })} />
          {rule.settings.enabled ? "on" : "off"}
        </label>
      </div>
      <p className="mt-1 text-xs text-slate-400">{rule.description}</p>
      {params.length > 0 && (
        <div className="mt-2 space-y-2 border-t border-ink-700 pt-2">
          {params.map(([n, p]) => <ParamInput key={n} name={`${rule.key}-${n}`} p={p} value={draft[n]} onChange={(v) => setDraft((d) => ({ ...d, [n]: v }))} />)}
          <div className="flex items-center gap-3">
            <button
              type="button"
              disabled={!dirty || busy}
              onClick={() => save(Object.fromEntries(params.map(([n]) => [n, draft[n]])))}
              className="btn"
            >
              Save
            </button>
            {dirty && <button type="button" onClick={() => setDraft(rule.settings)} className="btn-ghost">Undo</button>}
          </div>
        </div>
      )}
      {msg && <p className={`mt-1 text-xs ${msg.ok ? "text-bull" : "text-bear"}`} role="status">{msg.text}</p>}
    </div>
  );
}

export function AlertsView() {
  const r = useApi<AlertRules>("alerts/rules", 120_000);
  if (!r.data) return <Panel title="Alerts"><p className="text-slate-500">{r.loading ? "Loading…" : `Unavailable (${r.error})`}</p></Panel>;
  return (
    <div className="space-y-4">
      <PageHeader title="Alerts">
        The rules below are checked every minute against stored data (prices, news, the calendar, the team&apos;s decisions and the
        paper account). Each event raises one alert, shown in the bell at the top right and kept here, and sent to Telegram if you switch it on.
      </PageHeader>
      {!r.data.enabled && (
        <p className="rounded-md border border-gold-500/40 bg-gold-500/10 px-3 py-2 text-sm text-gold-300">Alert scanning is switched off (ALERTS_ENABLED=false).</p>
      )}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Feed rules={r.data.rules} />
        <div className="space-y-4">
          <TelegramPanel />
          <Panel title="Rules" testId="alerts-rules">
            <div className="space-y-3">{r.data.rules.map((x) => <RuleCard key={x.key} rule={x} onSaved={r.reload} />)}</div>
          </Panel>
          <Panel title="Delivery" testId="alerts-channels">
            <ul className="space-y-1 text-xs">
              {r.data.channels.map((c) => (
                <li key={c.name} className="flex justify-between">
                  <span className="text-slate-300">{c.label}</span>
                  <span className={c.status === "active" ? "text-bull" : "text-slate-500"}>{c.status}</span>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
      </div>
    </div>
  );
}
