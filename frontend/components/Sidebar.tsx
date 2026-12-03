"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { NAV } from "@/lib/nav";

export function Sidebar() {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="w-56 shrink-0 border-r border-ink-700 bg-ink-900">
      <div className="flex h-12 items-center gap-2 border-b border-ink-700 px-4">
        <span className="h-2.5 w-2.5 rounded-sm bg-gold-500" />
        <span className="text-sm font-semibold tracking-wide">Intelligence HQ</span>
      </div>
      <ul className="py-2">
        {NAV.map((n) => {
          const active = n.href === "/" ? path === "/" : path.startsWith(n.href);
          return (
            <li key={n.href}>
              <Link
                href={n.href}
                aria-current={active ? "page" : undefined}
                className={`block border-l-2 px-4 py-1.5 text-sm ${
                  active
                    ? "border-gold-500 bg-ink-800 text-white"
                    : "border-transparent text-slate-400 hover:bg-ink-850 hover:text-slate-200"
                }`}
              >
                {n.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
