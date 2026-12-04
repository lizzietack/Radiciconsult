"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ProviderStatusList } from "@/components/ProviderStatus";
import { Panel, Row } from "@/components/ui";
import { send } from "@/lib/alerts";
import { fmtTime } from "@/lib/time";
import type { ProviderStatus, SettingItem, SettingsData } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const show = (v: unknown, unit = "") =>
  typeof v === "boolean" ? (v ? "on" : "off") : v == null ? "—" : `${v}${unit && unit !== ": 1" ? ` ${unit}` : unit}`;

function SettingRow({ it, onSaved }: { it: SettingItem; onSaved: () => void }) {
  const [draft, setDraft] = useState<unknown>(it.value);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setDraft(it.value), [it.value]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(it.value);
  const id = `set-${it.key}`;

  async function save(body: Record<string, unknown>) {
    setBusy(true);
    setMsg(null);
    try {
      await send(`settings/${it.key}`, "PUT", body);
      setMsg({ ok: true, text: body.reset ? "Back to the .env value." : "Saved. Applies to the next run." });
      onSaved();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  let input: React.ReactNode;
  if (it.kind === "bool")
    input = <input id={id} type="checkbox" role="switch" checked={Boolean(draft)} onChange={(e) => setDraft(e.target.checked)} />;
  else if (it.kind === "choice")
    input = (
      <select id={id} value={String(draft)} onChange={(e) => setDraft(e.target.value)} className="rounded border border-ink-700 bg-ink-850 px-2 py-1 text-slate-200">
        {it.choices.map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  else
    input = (
      <input
        id={id}
        type="number"
        min={it.min ?? undefined}
        max={it.max ?? undefined}
        step={it.kind === "int" ? 1 : "any"}
        value={draft == null ? "" : String(draft)}
        onChange={(e) => setDraft(e.target.value === "" ? null : Number(e.target.value))}
        className="w-24 rounded border border-ink-700 bg-ink-850 px-2 py-1 text-right font-mono text-slate-200"
      />
    );

  return (
    <div className="border-t border-ink-800 py-2 first:border-0" data-testid={`setting-${it.key}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <label htmlFor={id} className="min-w-0 flex-1 text-slate-200">
          {it.label}
          {it.changed && <span className="ml-2 rounded border border-gold-500/40 px-1 text-[10px] uppercase text-gold-400">changed</span>}
        </label>
        <span className="flex items-center gap-1">
          {input}
          {it.unit && it.kind !== "bool" && <span className="text-xs text-slate-500">{it.unit}</span>}
        </span>
        <span className="flex gap-2 text-xs">
          <button type="button" disabled={!dirty || busy} onClick={() => save({ value: draft })} className="rounded border border-gold-500/50 px-2 py-0.5 text-gold-400 disabled:opacity-40">
            Save
          </button>
          {it.changed && (
            <button type="button" disabled={busy} onClick={() => save({ reset: true })} className="text-slate-400 hover:underline">
              Reset
            </button>
          )}
        </span>
      </div>
      <div className="text-[11px] text-slate-500">
        {it.help ? `${it.help} ` : ""}
        {it.kind !== "bool" && it.kind !== "choice" ? `Allowed ${it.min}–${it.max}. ` : ""}
        .env value: {show(it.default, it.unit)}.
      </div>
      {msg && <p role="status" className={`text-xs ${msg.ok ? "text-bull" : "text-bear"}`}>{msg.text}</p>}
    </div>
  );
}

function Fixed({ d }: { d: SettingsData["fixed"] }) {
  const m = d.models as Record<string, unknown>;
  const sch = d.schedules as Record<string, unknown>;
  const roles = Object.entries((m.role_models as Record<string, string>) ?? {});
  return (
    <>
      <Panel title="Safety" testId="settings-safety">
        <Row k="trading mode" v={<span className="text-gold-400">{d.safety.trading_mode.toUpperCase()}</span>} />
        <Row k="broker execution" v={d.safety.broker_execution} />
        <p className="mt-1 text-xs text-slate-500">Fixed. The system refuses to start in any other mode.</p>
      </Panel>
      <Panel title="Models" testId="settings-models">
        <Row k="final judge" v={m.claude_judge_enabled ? `${m.claude_judge_model} · effort ${m.claude_judge_effort}` : "off"} />
        <Row k="analysts" v={m.analyst_team_enabled ? String(m.analyst_model) : "off"} />
        {roles.map(([r, id]) => <Row key={r} k={`· ${r}`} v={id} />)}
        <Row k="strategist" v={String(m.strategist_model)} />
        <Row k="fallbacks" v={((m.llm_fallback_models as string[]) ?? []).join(", ") || "none"} />
        <Row k="cloud models for analysts" v={m.cloud_llm_enabled ? "allowed" : "not allowed"} />
        <p className="mt-1 text-xs text-slate-500">
          Details and usage on <Link href="/models" className="text-gold-400 hover:underline">Model Management</Link>.
        </p>
      </Panel>
      <Panel title="Schedules" testId="settings-schedules">
        <Row k="analyst team + Claude" v={sch.analysis_interval_minutes ? `every ${sch.analysis_interval_minutes} min` : "on demand"} />
        <Row k="paper trading" v={sch.paper_trading_enabled ? "every minute" : "off"} />
        <Row k="prediction checks" v={sch.prediction_scoring_enabled ? "every 5 min" : "off"} />
        <Row k="alerts" v={sch.alerts_enabled ? "every minute" : "off"} />
        <Row k="display time zone" v={String(sch.display_timezone)} />
      </Panel>
      <Panel title="Data and keys" testId="settings-keys">
        <Row k="price source" v={d.data.market_data_provider} />
        <Row k="data sync" v={d.data.data_sync_enabled ? "on" : "off"} />
        {Object.entries(d.data.keys_set).map(([k, set]) => (
          <Row key={k} k={`${k} key`} v={set ? <span className="text-bull">set</span> : <span className="text-slate-500">not set</span>} />
        ))}
        <Row k="paper starting balance" v={`$${d.paper_account.starting_balance.toLocaleString("en-US")}`} />
        <p className="mt-1 text-xs text-slate-500">Keys are never shown, only whether they are set.</p>
      </Panel>
    </>
  );
}

export function SettingsView() {
  const s = useApi<SettingsData>("settings", 60_000);
  const providers = useApi<Record<string, ProviderStatus>>("providers", 60_000);
  if (!s.data) return <Panel title="Settings"><p className="text-slate-500">{s.loading ? "Loading…" : `Unavailable (${s.error})`}</p></Panel>;
  const { groups, fixed, history } = s.data;
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-400">
        The values on the left can be changed here and apply from the next run or paper tick, without a restart. Each change is
        recorded below, and every past decision keeps the settings it was made with. Everything on the right is set in{" "}
        <code className="text-slate-300">.env</code> and needs <code className="text-slate-300">docker compose up -d</code> to change.
      </p>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="space-y-4">
          {groups.map((g) => (
            <Panel key={g.key} title={g.label} testId={`settings-group-${g.key}`}>
              {g.items.map((it) => <SettingRow key={it.key} it={it} onSaved={s.reload} />)}
            </Panel>
          ))}
          <Panel title="Change history" testId="settings-history">
            {history.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="text-slate-500"><tr className="[&>th]:pr-3"><th className="py-1">When</th><th>Setting</th><th>From</th><th>To</th><th /></tr></thead>
                  <tbody className="text-slate-300">
                    {history.map((h) => (
                      <tr key={h.id} className="border-t border-ink-700 [&>td]:pr-3">
                        <td className="whitespace-nowrap py-1 font-mono">{fmtTime(h.changed_at)}</td>
                        <td>{h.label}</td>
                        <td className="font-mono">{show(h.old)}</td>
                        <td className="font-mono">{show(h.new)}</td>
                        <td className="text-slate-500">{h.action === "reset" ? "reset to .env" : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <p className="text-slate-500">No setting has been changed from the dashboard.</p>}
          </Panel>
        </div>
        <div className="space-y-4">
          <Fixed d={fixed} />
          <Panel title="Provider status" testId="settings-providers">
            {providers.data ? <ProviderStatusList providers={providers.data} /> : <p className="text-slate-500">{providers.error ? `Unavailable (${providers.error})` : "Loading…"}</p>}
          </Panel>
          <Panel title="Alert rules">
            <p className="text-slate-400">Alert rules and thresholds are on the <Link href="/alerts" className="text-gold-400 hover:underline">Alerts</Link> page.</p>
          </Panel>
        </div>
      </div>
    </div>
  );
}
