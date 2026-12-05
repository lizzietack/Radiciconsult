import { Suspense } from "react";
import { DebateView } from "@/components/DebateView";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-slate-500">loading…</p>}>
      <DebateView />
    </Suspense>
  );
}
