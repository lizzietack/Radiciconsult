import type { AlertSeverity } from "@/lib/types";

export const SEVERITY_CLS: Record<AlertSeverity, string> = {
  critical: "border-bear/60 bg-bear/10 text-bear",
  warning: "border-gold-500/50 bg-gold-500/10 text-gold-400",
  info: "border-ink-700 bg-ink-850 text-slate-300",
};
export const SEVERITY_ICON: Record<AlertSeverity, string> = { critical: "▲", warning: "!", info: "i" };

/** Write through the proxy (only alert settings and read state are writable). Throws with the backend's reason. */
export async function send(path: string, method: "POST" | "PUT", body: unknown): Promise<unknown> {
  const res = await fetch(`/api/hq/${path}`, {
    method,
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data as { detail?: string; error?: string }).detail ?? (data as { error?: string }).error ?? `HTTP ${res.status}`);
  return data;
}
