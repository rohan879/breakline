import { useEffect, useState } from "react";

import { commitUrl, normaliseSummary, publicUrl } from "./model";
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

const EMPTY_SUMMARY: NormalisedEvidenceSummary = {
  generated_utc: "",
  git_sha: "",
  validation: [],
  engine: [],
  ai_contribution: [],
  speed: [],
  llm_micro: [],
  robustness: [],
  verification: [],
  cost_calibration: null,
  hydraulic_checks: [],
  user_value: [],
  claims: [],
};

async function loadSummary(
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
  return normaliseSummary(await response.json());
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
  const view = summary ?? EMPTY_SUMMARY;
  const props = { summary: view, base };

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-8">
      <header>
        <h1 className="text-2xl font-semibold">Evidence</h1>
        {summary !== null && (
          <p className="mt-1 text-xs text-muted">
            Generated {summary.generated_utc || "—"} from commit{" "}
            <a
              href={commitUrl(summary.git_sha)}
              target="_blank"
              rel="noreferrer"
              className="underline decoration-dotted underline-offset-2"
            >
              {summary.git_sha || "unknown"}
            </a>
            . Values are tagged measured (from logs and benchmarks) or estimated
            (cost model).
          </p>
        )}
      </header>
      {state.status === "loading" && (
        <p className="text-sm text-muted">Loading evidence…</p>
      )}
      {state.status === "error" && (
        <p className="text-sm text-flooded">
          Could not load summary.json: {state.message}
        </p>
      )}
      {state.status === "ready" && summary === null && (
        <p className="text-sm text-muted">
          summary.json is pending: run <code>breakline bench report</code> to
          generate it.
        </p>
      )}
      {state.status !== "loading" && (
        <>
          <ClaimsSection {...props} />
          <ValidationSection {...props} />
          <EngineSection {...props} />
          <AiContributionSection {...props} />
          <SpeedSection {...props} />
          <RobustnessSection {...props} />
          <CostSection {...props} />
          <UserValueSection {...props} />
        </>
      )}
    </div>
  );
}
