"use client";
import { useEffect, useState } from "react";

function fmt(d: Date, tz: string) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  }).format(d);
}

export function UtcAccraClock() {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="font-mono text-xs text-slate-400" suppressHydrationWarning>
      {now ? (
        <>
          <span className="text-slate-500">Accra</span> {fmt(now, "Africa/Accra")}
          <span className="hidden md:inline"> <span className="text-ink-600">·</span> <span className="text-slate-500">UTC</span> {fmt(now, "UTC")}</span>
        </>
      ) : "—"}
    </div>
  );
}
