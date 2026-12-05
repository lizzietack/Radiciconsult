"use client";
import { useSearchParams } from "next/navigation";

/** The market chosen with ?symbol= (gold when absent or malformed). */
export function useSymbol(): string {
  const s = useSearchParams().get("symbol")?.toUpperCase() ?? "";
  return /^[A-Z]{6}$/.test(s) ? s : "XAUUSD";
}
