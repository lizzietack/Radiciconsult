import { Suspense } from "react";
import { AnalystsView } from "@/components/AnalystsView";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-slate-500">loading…</p>}>
      <AnalystsView />
    </Suspense>
  );
}
