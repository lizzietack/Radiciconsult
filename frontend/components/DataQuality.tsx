import { Row, Status } from "@/components/ui";
import { fmtTime } from "@/lib/time";
import type { Snapshot } from "@/lib/types";

// Mirrors backend/app/data/snapshot.py (REQUIRED_TFS) and app/agents/analyst.py (TIMEFRAMES).
const REQUIRED = ["M15", "H1", "H4", "D1"];
const READ_BY_ANALYSTS = ["H1", "H4", "D1", "W1"];

/** Plain-language meaning of one snapshot issue code, e.g. "candles_M5:stale". */
export function explainIssue(code: string): string {
  const [input, status] = code.split(":");
  if (input.startsWith("candles_")) {
    const tf = input.slice(8);
    const role = REQUIRED.includes(tf) ? "required" : READ_BY_ANALYSTS.includes(tf) ? "optional, read by the analysts" : "optional, not read by the analysts";
    return `${tf} candles ${status} (${role})`;
  }
  const words: Record<string, string> = {
    "quote:missing": "no gold quote stored", "quote:stale": "the gold quote is too old",
    "quote:market_closed": "the gold quote is old because the market is closed",
    "macro:missing": "no FRED macro data stored", "news:none": "no relevant news stored",
  };
  return words[code] ?? code;
}

const STATUS_OK: Record<string, boolean | null> = { valid: true, warning: null, rejected: false };

/** The latest data snapshot: whether it is good enough to trade on, and exactly why not. */
export function DataQuality({ snap, compact = false }: { snap: Snapshot | null; compact?: boolean }) {
  if (!snap) return <p className="text-slate-500">No data snapshot yet. One is taken at the start of every analyst run.</p>;
  const q = snap.data_quality;
  return (
    <div data-testid="data-quality">
      <Row k="status" v={<Status ok={STATUS_OK[snap.validation_status] ?? null} label={snap.validation_status} />} />
      <Row k="taken" v={fmtTime(snap.created_at)} />
      {q.blocking.map((c) => <p key={c} className="text-xs text-bear">⛔ {explainIssue(c)}</p>)}
      {q.warnings.map((c) => <p key={c} className="text-xs text-gold-400">⚠ {explainIssue(c)}</p>)}
      {(q.notes ?? []).map((c) => <p key={c} className="text-xs text-slate-400">ℹ {explainIssue(c)}: noted, does not block a trade</p>)}
      {!q.blocking.length && !q.warnings.length && <p className="text-xs text-slate-400">{q.notes?.length ? "Every input the analysts rely on is fresh and valid." : "All inputs fresh and valid."}</p>}
      {!compact && (
        <table className="mt-2 w-full text-left text-xs">
          <thead className="text-slate-500"><tr><th className="py-1">Input</th><th>Freshness</th><th>Validation</th><th>Bars</th></tr></thead>
          <tbody className="font-mono text-slate-300">
            {Object.entries(q.inputs).map(([k, v]) => (
              <tr key={k} className="border-t border-ink-700">
                <td className="py-1">{k.replace("candles_", "")}{REQUIRED.includes(k.replace("candles_", "")) ? " *" : ""}</td>
                <td className={v.freshness.status === "fresh" ? "" : "text-gold-400"}>{v.freshness.status}</td>
                <td className={v.validation === "valid" ? "" : "text-gold-400"}>{v.validation}{v.issues.length ? ` (${v.issues.map((i) => i.code).slice(0, 2).join(", ")})` : ""}</td>
                <td>{v.bars}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!compact && <p className="mt-1 text-xs text-slate-500">* required: if stale or invalid, no analysis runs. Problems with other inputs the analysts read lower the status to warning, which blocks a trade by default. Notes (M5 or M30 stale, no news) are shown but do not block.</p>}
    </div>
  );
}
