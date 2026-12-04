import { fmtTime } from "@/lib/time";

/** Mirrors backend/app/predictions/horizons.py. */
const HOURS: Record<string, number> = { "4h": 4, "1d": 24, "3d": 72, "1w": 168 };
const LABEL: Record<string, string> = { "4h": "4 hours", "1d": "1 day", "3d": "3 days", "1w": "1 week" };
const LEGACY: Record<string, string> = { intraday: "1d", "1-3 days": "3d", "1-2 weeks": "1w" };

export function horizonLabel(h: string | null | undefined): string {
  if (!h) return "—";
  return LABEL[h] ?? h;
}

/** "1 day · checked 05 Dec 2026, 10:00:00 GMT" for a judgement made at `madeAt`. */
export function horizonWithCheck(h: string | null | undefined, madeAt: string): string {
  if (!h) return "—";
  const code = HOURS[h] ? h : LEGACY[h];
  if (!code) return h;
  const at = new Date(new Date(madeAt).getTime() + HOURS[code] * 3600_000).toISOString();
  return `${horizonLabel(h)} · checked against the market ${fmtTime(at)}`;
}
