"use client";
import {
  Bell, CalendarDays, History, ChartCandlestick, ChartColumn, Coins, Cpu, LayoutDashboard, Menu, MessagesSquare, Newspaper,
  Scale, Settings, Users, Wallet, X, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { NAV } from "@/lib/nav";

const ICON: Record<string, LucideIcon> = {
  "/": LayoutDashboard, "/gold": Coins, "/markets": ChartCandlestick, "/news": Newspaper, "/calendar": CalendarDays,
  "/analysts": Users, "/debate": MessagesSquare, "/consensus": Scale, "/models": Cpu, "/paper": Wallet,
  "/performance": ChartColumn, "/backtest": History, "/alerts": Bell, "/settings": Settings,
};
const GROUPS = [...new Set(NAV.map((n) => n.group))];

function Brand() {
  return (
    <Link href="/" className="flex h-header items-center gap-2.5 border-b border-ink-700 px-4">
      <span className="flex h-6 w-6 items-center justify-center rounded bg-gold-500 font-mono text-[11px] font-semibold text-ink-950">Au</span>
      <span className="text-sm font-semibold tracking-wide text-white">Intelligence HQ</span>
    </Link>
  );
}

function Links({ path, onNavigate }: { path: string; onNavigate?: () => void }) {
  return (
    <div className="flex-1 overflow-y-auto py-3">
      {GROUPS.map((g) => (
        <div key={g || "top"} className={g ? "mt-4" : ""}>
          {g && <div className="px-4 pb-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{g}</div>}
          <ul className="space-y-0.5 px-2">
            {NAV.filter((n) => n.group === g).map((n) => {
              const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
              const Icon = ICON[n.href];
              return (
                <li key={n.href}>
                  <Link
                    href={n.href}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={`group flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] transition-colors ${
                      active ? "bg-gold-500/10 text-gold-300" : "text-slate-400 hover:bg-ink-800 hover:text-slate-100"
                    }`}
                  >
                    <Icon aria-hidden className={`h-4 w-4 shrink-0 ${active ? "text-gold-400" : "text-slate-500 group-hover:text-slate-300"}`} strokeWidth={1.75} />
                    {n.label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** Fixed sidebar from 1024 px; below that, a menu button opens it as a drawer. */
export function Sidebar() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", esc);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", esc);
      document.body.style.overflow = "";
    };
  }, [open]);

  return (
    <>
      <nav aria-label="Main" className="sticky top-0 hidden h-screen w-sidebar shrink-0 flex-col border-r border-ink-700 bg-ink-900 lg:flex">
        <Brand />
        <Links path={path} />
        <p className="border-t border-ink-700 px-4 py-3 text-[11px] leading-snug text-slate-500">Research and paper trading only. Not financial advice.</p>
      </nav>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Open menu"
        aria-expanded={open}
        className="fixed left-3 top-2.5 z-30 flex h-9 w-9 items-center justify-center rounded-md text-slate-300 hover:bg-ink-800 lg:hidden"
      >
        <Menu className="h-5 w-5" aria-hidden />
      </button>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-ink-950/70" onClick={() => setOpen(false)} aria-hidden />
          <nav aria-label="Menu" className="absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col border-r border-ink-700 bg-ink-900 shadow-2xl">
            <div className="flex items-center justify-between pr-2">
              <Brand />
              <button type="button" onClick={() => setOpen(false)} aria-label="Close menu" className="flex h-9 w-9 items-center justify-center rounded-md text-slate-400 hover:bg-ink-800">
                <X className="h-5 w-5" aria-hidden />
              </button>
            </div>
            <Links path={path} onNavigate={() => setOpen(false)} />
          </nav>
        </div>
      )}
    </>
  );
}
