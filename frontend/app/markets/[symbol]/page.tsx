import { redirect } from "next/navigation";

/** Alert links point here for markets other than gold; the decision for a market lives in the Consensus Centre. */
export default async function Page({ params }: { params: Promise<{ symbol: string }> }) {
  const { symbol } = await params;
  const s = symbol.toUpperCase();
  redirect(/^[A-Z]{6}$/.test(s) && s !== "XAUUSD" ? `/consensus?symbol=${s}` : "/consensus");
}
