/** Formatting shared by the paper pages and the (server-rendered) Overview. */

export const EXIT_LABEL: Record<string, string> = {
  target: "target", gap_target: "target (gapped through)", stop: "stop", gap_stop: "stop (gapped through)",
  time: "time limit", opposite_signal: "opposite decision",
};

export const usd = (n: number | null | undefined, sign = false) =>
  n == null ? "—" : `${sign && n > 0 ? "+" : n < 0 ? "−" : ""}$${Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const px = (n: number | null | undefined) => (n == null ? "—" : n.toFixed(2));
export const pnlCls = (n: number | null | undefined) => (n == null || n === 0 ? "" : n > 0 ? "text-bull" : "text-bear");
