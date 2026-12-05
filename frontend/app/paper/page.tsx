import { Suspense } from "react";
import { PaperView } from "@/components/PaperView";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-slate-500">loading…</p>}>
      <PaperView />
    </Suspense>
  );
}
