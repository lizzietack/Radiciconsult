/** Per-market display rules (mirrors backend app/data/instruments.py). A missing symbol means gold. */
const DIGITS: Record<string, number> = {
  XAUUSD: 2, XAGUSD: 3, EURUSD: 5, GBPUSD: 5, USDJPY: 3, AUDUSD: 5, NZDUSD: 5, USDCHF: 5, USDCAD: 5,
  BTCUSD: 2, ETHUSD: 2, SOLUSD: 2, XRPUSD: 4,
};
const CRYPTO = new Set(["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD"]);

export const digitsFor = (sym?: string | null) => DIGITS[sym ?? "XAUUSD"] ?? 2;
export const unitFor = (sym?: string | null) => {
  const s = sym ?? "XAUUSD";
  return s.startsWith("XA") ? "oz" : CRYPTO.has(s) ? "coins" : "units";
};
export const isCrypto = (sym?: string | null) => CRYPTO.has(sym ?? "");
export const fmtPx = (sym: string | null | undefined, n: number | null | undefined) => (n == null ? "—" : n.toFixed(digitsFor(sym)));
/** Quantities: oz to 0.01, units as whole numbers, coins to the step's precision. */
export const fmtQty = (sym: string | null | undefined, q: number | null | undefined) =>
  q == null ? "—" : unitFor(sym) === "units" ? q.toLocaleString("en-US", { maximumFractionDigits: 0 })
    : unitFor(sym) === "coins" ? q.toLocaleString("en-US", { maximumFractionDigits: 4 }) : q.toFixed(2);
