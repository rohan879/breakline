import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type { DataIndex, SessionInfo, SiteSummary } from "../../contracts";
import { dataSource } from "../../datasource";
import {
  armLabel,
  csiLabel,
  formatUtcDate,
  racePair,
  sessionTitle,
  showcaseSessions,
  siteName,
  validationLabel,
} from "../landing";
import { Panel } from "../Panel";

function SiteCard({ site }: { site: SiteSummary }) {
  return (
    <article
      data-testid="site-card"
      className="rounded border border-panel bg-panel/40 p-4"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="font-medium">{site.name}</h3>
          <p className="text-xs text-muted">{site.river}</p>
        </div>
        <span
          className={`shrink-0 rounded border px-1.5 py-0.5 text-xs ${
            site.validated
              ? "border-protected text-protected"
              : "border-flooded text-flooded"
          }`}
        >
          {validationLabel(site)}
        </span>
      </div>
      <p className="mt-2 text-xs tabular-nums text-muted">
        {csiLabel(site.csi)}
      </p>
      <Link
        to={`/new/${site.site_id}`}
        className="mt-3 inline-block text-xs text-text underline-offset-2 hover:underline"
      >
        Start a session →
      </Link>
    </article>
  );
}

function SessionCard({
  session,
  sites,
}: {
  session: SessionInfo;
  sites: SiteSummary[];
}) {
  const title = sessionTitle(session, sites);
  return (
    <article
      data-testid="showcase-session"
      className="rounded border border-panel bg-panel/40 p-4"
    >
      <div className="flex items-start justify-between gap-2">
        <Link
          to={`/s/${session.session_id}`}
          className="font-medium underline-offset-2 hover:underline"
        >
          {title}
        </Link>
        <span
          className={`shrink-0 rounded border px-1.5 py-0.5 text-xs ${
            session.arm.arm_id === "ultrafast"
              ? "border-ultrafast text-ultrafast"
              : "border-panel text-muted"
          }`}
        >
          {armLabel(session.arm.arm_id)}
        </span>
      </div>
      <p className="mt-1 text-xs text-muted">
        {siteName(sites, session.site_id)} · {session.brief.event_id} ·{" "}
        {formatUtcDate(session.created_utc)}
      </p>
      <div className="mt-3 flex gap-3 text-xs">
        <Link
          to={`/s/${session.session_id}`}
          className="text-text underline-offset-2 hover:underline"
        >
          Open session
        </Link>
        <Link
          to={`/hero/${session.session_id}`}
          className="text-text underline-offset-2 hover:underline"
        >
          3D flood replay
        </Link>
      </div>
    </article>
  );
}

export function LandingPage() {
  const [index, setIndex] = useState<DataIndex | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    dataSource
      .index()
      .then((loaded) => {
        if (!cancelled) {
          setIndex(loaded);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (error !== null) {
    return (
      <div className="mx-auto max-w-6xl p-8">
        <h1 className="text-2xl font-semibold">Breakline</h1>
        <p role="alert" className="mt-4 text-sm text-flooded">
          Failed to load the index: {error}
        </p>
      </div>
    );
  }

  if (index === null) {
    return (
      <div className="mx-auto max-w-6xl p-8">
        <h1 className="text-2xl font-semibold">Breakline</h1>
        <p className="mt-4 text-sm text-muted">Loading…</p>
      </div>
    );
  }

  const sessions = showcaseSessions(index);
  const firstSession = sessions[0];
  const firstSite = index.sites[0];
  const pair = racePair(index);

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6 p-8">
      <header>
        <h1 className="text-2xl font-semibold">Breakline</h1>
        <p className="mt-1 text-sm text-muted">
          AI-proposed flood-defence schemes, checked by a flood simulator on
          real UK floods.
        </p>
      </header>

      <Panel label="The story">
        <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StoryStep
            n={1}
            title="Flood replay"
            text="Watch the recorded flood move over the 3D terrain and buildings."
            to={
              firstSession !== undefined
                ? `/hero/${firstSession.session_id}`
                : null
            }
            cta="3D flood replay"
          />
          <StoryStep
            n={2}
            title="Search"
            text="See the AI propose defences round by round and the simulator score each one."
            to={
              firstSession !== undefined
                ? `/s/${firstSession.session_id}`
                : firstSite !== undefined
                  ? `/new/${firstSite.site_id}`
                  : null
            }
            cta={firstSession !== undefined ? "Open session" : "Start a session"}
          />
          <StoryStep
            n={3}
            title="Race"
            text="Two sessions replay side by side against one target score."
            to={
              pair !== null ? `/race?a=${pair.a}&b=${pair.b}` : "/race"
            }
            cta="Race"
          />
          <StoryStep
            n={4}
            title="Evidence"
            text="Measured results, with their sources and limits."
            to="/evidence"
            cta="Evidence"
          />
        </ol>
      </Panel>

      <Panel label="Sites">
        {index.sites.length === 0 ? (
          <p className="text-xs">No sites available.</p>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {index.sites.map((site) => (
              <SiteCard key={site.site_id} site={site} />
            ))}
          </div>
        )}
      </Panel>

      <Panel label="Showcase sessions">
        {sessions.length === 0 ? (
          <p className="text-xs">No showcase sessions exported yet.</p>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            {sessions.map((session) => (
              <SessionCard
                key={session.session_id}
                session={session}
                sites={index.sites}
              />
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

function StoryStep({
  n,
  title,
  text,
  to,
  cta,
}: {
  n: number;
  title: string;
  text: string;
  to: string | null;
  cta: string;
}) {
  return (
    <li data-testid="story-step" className="flex flex-col gap-1 text-xs">
      <span className="text-muted">
        {n} · {title}
      </span>
      <span className="text-text">{text}</span>
      {to !== null ? (
        <Link
          to={to}
          className="mt-1 text-text underline-offset-2 hover:underline"
        >
          {cta} →
        </Link>
      ) : (
        <span className="mt-1 text-muted">Not exported yet</span>
      )}
    </li>
  );
}
