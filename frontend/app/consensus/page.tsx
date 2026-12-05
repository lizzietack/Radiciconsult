import { Suspense } from "react";
import { ConsensusView } from "@/components/ConsensusView";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-slate-500">loading…</p>}>
      <ConsensusView />
    </Suspense>
  );
}
