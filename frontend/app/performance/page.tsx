import { AccuracyView } from "@/components/AccuracyView";
import { PerformanceView } from "@/components/PerformanceView";
import { PageHeader } from "@/components/ui";

export default function Page() {
  return (
    <div className="space-y-6">
      <PageHeader title="Performance Analytics">How right the AI calls were, and what the simulated paper account made from them.</PageHeader>
      <AccuracyView />
      <section className="space-y-2 border-t border-ink-700 pt-6">
        <h2 className="text-base font-semibold text-white">Paper trading results</h2>
        <PerformanceView />
      </section>
    </div>
  );
}
