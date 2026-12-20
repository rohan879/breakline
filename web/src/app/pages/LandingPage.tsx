import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type { DataIndex, SessionInfo, SiteSummary } from "../../contracts";
import { dataSource } from "../../datasource";
import {
  armLabel,
  csiLabel,
  formatUtcDate,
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

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6 p-8">
      <header>
        <h1 className="text-2xl font-semibold">Breakline</h1>
        <p className="mt-1 text-sm text-muted">
          AI-proposed flood-defence schemes, checked by a flood simulator on
          real UK floods.
        </p>
      </header>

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

      <Panel label="Explore">
        <div className="flex flex-wrap gap-4 text-xs">
          {firstSession !== undefined && (
            <Link
              to={`/hero/${firstSession.session_id}`}
              className="text-text underline-offset-2 hover:underline"
            >
              3D flood replay
            </Link>
          )}
          <Link
            to="/race"
            className="text-text underline-offset-2 hover:underline"
          >
            Race
          </Link>
          <Link
            to="/evidence"
            className="text-text underline-offset-2 hover:underline"
          >
            Evidence
          </Link>
        </div>
      </Panel>
    </div>
  );
}
