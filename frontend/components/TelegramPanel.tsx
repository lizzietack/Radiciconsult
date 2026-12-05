"use client";
import { useEffect, useState } from "react";
import { Panel, Row, Status } from "@/components/ui";
import { send } from "@/lib/alerts";
import { fmtTime } from "@/lib/time";
import type { AlertSeverity, TelegramChats, TelegramOverview } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const SEV_LABEL: Record<AlertSeverity, string> = { info: "everything (info and above)", warning: "warning and critical", critical: "critical only" };

function Setup() {
  return (
    <div className="space-y-2 text-xs text-slate-300" data-testid="tg-setup">
      <p className="text-slate-400">Telegram is not set up. It needs a bot of your own (free, about two minutes):</p>
      <ol className="list-decimal space-y-1 pl-5">
        <li>In Telegram, open <span className="font-mono">@BotFather</span>, send <span className="font-mono">/newbot</span> and follow the prompts.</li>
        <li>Copy the token it gives you into <span className="font-mono">.env</span> as <span className="font-mono">TELEGRAM_BOT_TOKEN=…</span> (never paste it anywhere else).</li>
        <li>Run <span className="font-mono">docker compose up -d</span> and reload this page.</li>
      </ol>
    </div>
  );
}

export function TelegramPanel() {
  const t = useApi<TelegramOverview>("alerts/channels/telegram", 60_000);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [chats, setChats] = useState<TelegramChats | null>(null);
  const [manual, setManual] = useState("");
  const [minSev, setMinSev] = useState<AlertSeverity>("warning");
  const [rules, setRules] = useState<string[]>([]);
  const s = t.data?.settings;
  useEffect(() => {
    if (s) {
      setMinSev(s.min_severity);
      setRules(s.rules);
    }
  }, [s]);

  async function act(fn: () => Promise<unknown>, ok: string | ((r: unknown) => string)) {
    setBusy(true);
    setMsg(null);
    try {
      const r = await fn();
      setMsg({ ok: true, text: typeof ok === "string" ? ok : ok(r) });
      t.reload();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }

  if (!t.data) return <Panel title="Telegram" testId="tg-panel"><p className="text-slate-500">{t.loading ? "Loading…" : `Unavailable (${t.error})`}</p></Panel>;
  const d = t.data;
  const dirty = !!s && (minSev !== s.min_severity || JSON.stringify(rules) !== JSON.stringify(s.rules));
  const status = !d.token_set ? "not set up" : d.active ? "on" : "off";

  return (
    <Panel title="Telegram" testId="tg-panel" actions={<span className="text-xs"><Status ok={d.token_set ? d.active : null} label={status} /></span>}>
      {!d.token_set ? (
        <Setup />
      ) : (
        <div className="space-y-4 text-xs">
          <section className="space-y-2" aria-label="Chat">
            <Row k="Sends to" v={d.settings.chat_id ? `${d.settings.chat_name || "chat"} (${d.settings.chat_id})` : "no chat chosen"} />
            <p className="text-slate-400">Send any message to your bot in Telegram first, then look it up here.</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn" disabled={busy} onClick={() => act(async () => { const r = (await send("alerts/channels/telegram/chats", "POST", {})) as TelegramChats; setChats(r); if (r.error) throw new Error(r.error); return r; }, (r) => { const c = r as TelegramChats; return c.chats.length ? `Found ${c.chats.length} chat(s) for @${c.bot}.` : `No recent messages to @${c.bot}. Send it a message, then try again.`; })}>
                Find my chat
              </button>
            </div>
            {!!chats?.chats.length && (
              <ul className="space-y-1" data-testid="tg-chats">
                {chats.chats.map((c) => (
                  <li key={c.chat_id} className="flex items-center justify-between gap-2 rounded border border-ink-700 px-2 py-1">
                    <span className="min-w-0 truncate text-slate-200">{c.name || c.chat_id} <span className="text-slate-500">· {c.type} · {c.chat_id}</span></span>
                    <button type="button" className="btn-ghost shrink-0" disabled={busy} onClick={() => act(() => send("alerts/channels/telegram", "PUT", { chat_id: c.chat_id, chat_name: c.name }), "Chat saved.")}>Use this chat</button>
                  </li>
                ))}
              </ul>
            )}
            <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); act(() => send("alerts/channels/telegram", "PUT", { chat_id: manual.trim(), chat_name: "entered by hand" }), "Chat saved."); }}>
              <label htmlFor="tg-chat-id" className="text-slate-400">or enter a chat id</label>
              <input id="tg-chat-id" value={manual} onChange={(e) => setManual(e.target.value)} placeholder="123456789 or @channel" className="field w-44 font-mono" />
              <button type="submit" className="btn-ghost" disabled={busy || !manual.trim()}>Save</button>
            </form>
          </section>

          <section className="space-y-2 border-t border-ink-700 pt-3" aria-label="What to send">
            <label className="flex items-center gap-2 text-slate-300">
              <input type="checkbox" role="switch" aria-label="Telegram on" checked={d.settings.enabled} disabled={busy || (!d.settings.chat_id && !d.settings.enabled)} onChange={(e) => act(() => send("alerts/channels/telegram", "PUT", { enabled: e.target.checked }), e.target.checked ? "Telegram is on: new alerts will be sent." : "Telegram is off.")} />
              Send alerts to Telegram
            </label>
            <label htmlFor="tg-sev" className="flex items-center justify-between gap-2 text-slate-400">
              Send
              <select id="tg-sev" value={minSev} onChange={(e) => setMinSev(e.target.value as AlertSeverity)} className="field">
                {d.severities.map((v) => <option key={v} value={v}>{SEV_LABEL[v]}</option>)}
              </select>
            </label>
            <fieldset>
              <legend className="text-slate-400">From these rules</legend>
              <div className="mt-1 grid grid-cols-1 gap-1 sm:grid-cols-2">
                {d.rules.map((r) => (
                  <label key={r.key} className="flex items-center gap-1.5 text-slate-300">
                    <input type="checkbox" checked={rules.includes(r.key)} onChange={(e) => setRules(e.target.checked ? [...rules, r.key] : rules.filter((x) => x !== r.key))} />
                    {r.label}
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="flex gap-2">
              <button type="button" className="btn" disabled={busy || !dirty || !rules.length} onClick={() => act(() => send("alerts/channels/telegram", "PUT", { min_severity: minSev, rules }), "Saved.")}>Save filters</button>
              {dirty && <button type="button" className="btn-ghost" onClick={() => { setMinSev(d.settings.min_severity); setRules(d.settings.rules); }}>Undo</button>}
            </div>
            <p className="text-slate-500">Only alerts raised after Telegram is switched on are sent. A rule must also be on (in Rules) to raise alerts at all.</p>
          </section>

          <section className="space-y-2 border-t border-ink-700 pt-3" aria-label="Test and history">
            <button type="button" className="btn" disabled={busy || !d.settings.chat_id} onClick={() => act(async () => { const r = (await send("alerts/channels/telegram/test", "POST", {})) as { ok: boolean; error?: string }; if (!r.ok) throw new Error(`Telegram refused the test: ${r.error}`); return r; }, "Test message sent. Check Telegram.")}>
              Send test message
            </button>
            {d.last_test && (
              <Row k="Last test" v={<span className={d.last_test.ok ? "text-bull" : "text-bear"}>{d.last_test.ok ? "delivered" : `failed: ${d.last_test.error}`} · {fmtTime(d.last_test.at)}</span>} />
            )}
            <Row k="Last 24 h" v={`${d.last_24h.sent} sent · ${d.last_24h.pending + d.last_24h.failed} waiting · ${d.last_24h.gave_up} not sent`} />
            <Row k="Last sent" v={d.last_sent_at ? fmtTime(d.last_sent_at) : "never"} />
            {d.last_error && <Row k="Last problem" v={<span className="text-bear">{d.last_error.error}{d.last_error.at ? ` · ${fmtTime(d.last_error.at)}` : ""}</span>} />}
          </section>
        </div>
      )}
      {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-bull" : "text-bear"}`} role="status" data-testid="tg-msg">{msg.text}</p>}
    </Panel>
  );
}
