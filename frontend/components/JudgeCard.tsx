import { Row } from "@/components/ui";
import { horizonWithCheck } from "@/lib/horizon";
import { fmtTime } from "@/lib/time";
import type { JudgeLatest } from "@/lib/types";

const COLOR: Record<string, string> = {
  BULLISH: "text-bull", BEARISH: "text-bear", NEUTRAL: "text-slate-300", NO_TRADE: "text-gold-400",
};

/** Claude's final judgement. Shows exactly what was stored: no verdict means none was produced. */
export function JudgeCard({ data, full = false }: { data: JudgeLatest; full?: boolean }) {
  const { judge: j, verdict: v } = data;
  if (!j.configured) {
    return <p className="text-slate-500">Claude judge not configured: add ANTHROPIC_API_KEY to .env.</p>;
  }
  if (!j.enabled) return <p className="text-slate-500">Claude judge is turned off (CLAUDE_JUDGE_ENABLED=false).</p>;
  if (!v) {
    return (
      <p data-testid="judge-none" className="text-slate-500">
        No judgement yet. {j.interval_minutes > 0 ? `Runs every ${j.interval_minutes} min while the market is open.` : "Runs on request only."}
      </p>
    );
  }
  return (
    <div data-testid="judge-verdict" className="space-y-2">
      <div className="flex items-baseline justify-between">
        <span className={`text-xl font-semibold ${COLOR[v.direction]}`}>{v.direction.replace("_", " ")}</span>
        {v.confidence !== null && <span className="font-mono text-slate-300">{v.confidence}% confidence</span>}
      </div>
      {v.status === "ok" ? (
        <p className="text-slate-300">{v.verdict.summary}</p>
      ) : (
        <p className="text-gold-400">{v.status === "skipped" ? "Not judged: " : "Judge failed: "}{v.error}</p>
      )}
      {full && v.status === "ok" && (
        <div className="space-y-2 text-xs">
          {v.verdict.key_drivers?.length ? <div><b className="text-slate-400">Drivers</b><ul className="list-disc pl-4">{v.verdict.key_drivers.map((d, i) => <li key={i}>{d}</li>)}</ul></div> : null}
          {v.verdict.risks?.length ? <div><b className="text-slate-400">Risks</b><ul className="list-disc pl-4">{v.verdict.risks.map((d, i) => <li key={i}>{d}</li>)}</ul></div> : null}
          {v.verdict.data_concerns?.length ? <div><b className="text-gold-400">Data concerns</b><ul className="list-disc pl-4">{v.verdict.data_concerns.map((d, i) => <li key={i}>{d}</li>)}</ul></div> : null}
        </div>
      )}
      {v.status === "ok" && <Row k="horizon" v={<span className="font-sans">{horizonWithCheck(v.verdict.horizon, v.created_at)}</span>} />}
      {v.status === "ok" && <Row k="wrong if" v={<span className="font-sans">{v.verdict.invalidation}</span>} />}
      <Row k="as of" v={fmtTime(v.created_at)} />
      <Row k="model" v={v.served_model ?? v.requested_model} />
      <Row k="calls today" v={j.calls_today === null ? "—" : `${j.calls_today}/${j.max_calls_per_day}`} />
      <p className="text-xs text-slate-500">Research opinion for paper trading only. Not financial advice.</p>
    </div>
  );
}
