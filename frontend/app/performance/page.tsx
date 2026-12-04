import { AccuracyView } from "@/components/AccuracyView";
import { PerformanceView } from "@/components/PerformanceView";

export default function Page() {
  return (
    <div className="space-y-8">
      <AccuracyView />
      <div>
        <h2 className="mb-2 text-base font-semibold">Paper trading results</h2>
        <PerformanceView />
      </div>
    </div>
  );
}
