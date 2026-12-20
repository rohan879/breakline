import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { claimStatus, commitUrl, evidenceResults, normaliseSummary, publicUrl } from "./model";
import {
  AiContributionSection,
  ClaimsSection,
  CostSection,
  EngineSection,
  RobustnessSection,
  SpeedSection,
  UserValueSection,
  ValidationSection,
} from "./Sections";
import type { NormalisedEvidenceSummary } from "./types";

export async function loadSummary(
  url: string,
  signal: AbortSignal,
): Promise<NormalisedEvidenceSummary | null> {
  const response = await fetch(url, { signal });
  if (response.status === 404) {
    return null;
  }
  if (!response.ok) {
    throw new Error(
      `GET ${url} failed: ${response.status} ${response.statusText}`,
    );
  }
  // Cloudflare Pages and Vite's SPA fallback answer a missing file with
  // index.html and 200; treat non-JSON as missing ("pending").
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.toLowerCase().includes("json")) {
    return null;
  }
  return evidenceResults(normaliseSummary(await response.json()));
}

type LoadState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; summary: NormalisedEvidenceSummary | null };

export function EvidencePage() {
  const base = import.meta.env.BASE_URL;
  const [state, setState] = useState<LoadState>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    loadSummary(publicUrl(base, "evidence/summary.json"), controller.signal)
      .then((summary) => {
        if (!controller.signal.aborted) {
          setState({ status: "ready", summary });
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        setState({
          status: "error",
          message: error instanceof Error ? error.message : String(error),
        });
      });
    return () => controller.abort();
  }, [base]);

  const summary = state.status === "ready" ? state.summary : null;
  return (
    <div className="mx-auto w-full max-w-6xl space-y-5 p-8">
      <header className="flex items-center justify-between">
        <h1 className="text-title font-bold">Evidence</h1>
        <Link to="/" className="text-ui font-semibold text-action hover:underline">
          Back to Breakline
        </Link>
      </header>
      {state.status === "loading" && (
        <p role="status" className="text-muted">Loading evidence…</p>
      )}
      {state.status === "error" && (
        <p role="alert" className="text-body text-flooded">
          Could not load benchmark results. {state.message}
        </p>
      )}
      {state.status === "ready" && (
        summary
          ? <Results summary={summary} base={base} />
          : <p role="status" className="border-t border-rule pt-5 text-section">Benchmark results pending</p>
      )}
    </div>
  );
}

export function Results({ summary, base }: { summary: NormalisedEvidenceSummary; base: string }) {
  const props = { summary, base };
  const hasCosts = summary.cost_calibration !== null || summary.ai_contribution.length > 0;
  const noTrial = summary.claims.some((claim) => claimStatus(claim, false) === "not measured");
  return (
    <>
      {(summary.generated_utc || (summary.git_sha && summary.git_sha !== "unknown")) && (
        <p className="text-ui text-muted">
          {summary.generated_utc && <>Generated {summary.generated_utc}. </>}
          {summary.git_sha && summary.git_sha !== "unknown" && (
            <a
              href={commitUrl(summary.git_sha)}
              target="_blank"
              rel="noreferrer"
              className="text-action hover:underline"
            >
              Commit {summary.git_sha}
            </a>
          )}
        </p>
      )}
      {summary.claims.length > 0 && <ClaimsSection {...props} />}
      {(summary.validation.length > 0 || summary.hydraulic_checks.length > 0) && (
        <ValidationSection {...props} />
      )}
      {(summary.engine.length > 0 || summary.llm_micro.length > 0) && (
        <EngineSection {...props} />
      )}
      {summary.ai_contribution.length > 0 && <AiContributionSection {...props} />}
      {summary.speed.length > 0 && <SpeedSection {...props} />}
      {(summary.robustness.length > 0 || summary.verification.length > 0) && (
        <RobustnessSection {...props} />
      )}
      {hasCosts && <CostSection {...props} />}
      {(summary.user_value.length > 0 || noTrial) && <UserValueSection {...props} />}
    </>
  );
}
