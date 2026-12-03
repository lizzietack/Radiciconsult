import { NAV } from "@/lib/nav";

export function PlannedSection({ href }: { href: string }) {
  const item = NAV.find((n) => n.href === href)!;
  return (
    <div className="max-w-2xl">
      <h1 className="text-lg font-semibold">{item.label}</h1>
      <p className="mt-1 text-sm text-slate-400">{item.description}</p>
      <div data-testid="planned" className="mt-6 rounded-md border border-dashed border-ink-600 p-5 text-sm text-slate-400">
        This section is delivered in <span className="text-gold-400">Phase {item.phase}</span>. It intentionally shows
        no data until it is backed by a real, verified integration.
      </div>
    </div>
  );
}
