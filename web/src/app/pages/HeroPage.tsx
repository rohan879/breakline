import { lazy, Suspense } from "react";
import { useParams, useSearchParams } from "react-router-dom";

// three.js stays out of the main bundle (WEB §5).
const Hero3D = lazy(() => import("../../hero3d"));

export function HeroPage() {
  const { sessionId } = useParams();
  const [params] = useSearchParams();

  if (sessionId === undefined) {
    return null;
  }
  return (
    // Full screen over the shell (WEB §4: "Full-screen 3D").
    <div className="fixed inset-0 z-40">
      <Suspense
        fallback={<p className="p-4 text-sm text-muted">Loading 3D view…</p>}
      >
        <Hero3D
          sessionId={sessionId}
          runId={params.get("run") || undefined}
          compareRunId={params.get("compare") || null}
          capture={params.get("capture") === "1"}
        />
      </Suspense>
    </div>
  );
}
