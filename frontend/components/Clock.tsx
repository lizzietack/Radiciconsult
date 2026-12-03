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
      {now ? <>Accra {fmt(now, "Africa/Accra")} · UTC {fmt(now, "UTC")}</> : "—"}
    </div>
  );
}
