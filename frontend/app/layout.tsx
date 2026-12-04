import type { Metadata } from "next";
import "./globals.css";
import { Sidebar } from "@/components/Sidebar";
import { AlertBell } from "@/components/AlertBell";
import { UtcAccraClock } from "@/components/Clock";

export const metadata: Metadata = {
  title: "Trading Intelligence HQ",
  description: "Multi-agent research and paper-trading command centre (XAUUSD first).",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen">
        <div className="flex min-h-screen">
          <Sidebar />
          <div className="flex min-w-0 flex-1 flex-col">
            <header className="flex h-12 items-center justify-between border-b border-ink-700 bg-ink-900 px-5">
              <span
                data-testid="mode-badge"
                className="rounded border border-gold-500/40 bg-gold-500/10 px-2 py-0.5 font-mono text-xs uppercase tracking-wider text-gold-400"
              >
                Research + paper trading only
              </span>
              <div className="flex items-center gap-3">
                <UtcAccraClock />
                <AlertBell />
              </div>
            </header>
            <main className="flex-1 p-5">{children}</main>
          </div>
        </div>
      </body>
    </html>
  );
}
