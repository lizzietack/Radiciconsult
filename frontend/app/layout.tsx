import type { Metadata, Viewport } from "next";
import "./globals.css";
import { AlertBell } from "@/components/AlertBell";
import { UtcAccraClock } from "@/components/Clock";
import { Sidebar } from "@/components/Sidebar";

export const metadata: Metadata = {
  title: "Trading Intelligence HQ",
  description: "Multi-agent research and paper-trading command centre (XAUUSD first).",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#020617" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-gold-500 focus:px-3 focus:py-1 focus:text-ink-950">
          Skip to content
        </a>
        <div className="flex min-h-screen">
          <Sidebar />
          <div className="flex min-w-0 flex-1 flex-col">
            <header className="sticky top-0 z-20 flex h-header items-center justify-between gap-3 border-b border-ink-700 bg-ink-950/85 pl-14 pr-3 backdrop-blur lg:px-6">
              <span
                data-testid="mode-badge"
                className="chip border-gold-500/40 bg-gold-500/10 font-mono text-gold-400"
                title="No broker connection exists; every trade is simulated."
              >
                <span className="hidden sm:inline">Research + paper trading only</span>
                <span className="sm:hidden" aria-hidden>Paper only</span>
                <span className="sr-only sm:hidden">Research + paper trading only</span>
              </span>
              <div className="flex items-center gap-2 sm:gap-4">
                <UtcAccraClock />
                <AlertBell />
              </div>
            </header>
            <main id="main" className="mx-auto w-full max-w-[1680px] flex-1 p-4 lg:p-6">{children}</main>
          </div>
        </div>
      </body>
    </html>
  );
}
