import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type { DataIndex, SessionInfo, SiteSummary } from "../../contracts";
import { dataSource } from "../../datasource";
import { racePath } from "../../race/model";
import {
  armLabel,
  csiLabel,
  formatUtcDate,
  methodLabel,
  resolveStory,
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
      className="rounded-md bg-raised p-4"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-body font-semibold">{site.name}</h3>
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
        className="mt-3 inline-block text-ui text-action underline-offset-2 hover:underline"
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
      className="rounded-md bg-raised p-4"
    >
      <div className="flex items-start justify-between gap-2">
        <Link
          to={`/s/${session.session_id}`}
          className="font-semibold underline-offset-2 hover:underline"
        >
          {title}
        </Link>
        <span
          className={`shrink-0 rounded border px-1.5 py-0.5 text-xs ${
            session.arm.arm_id === "ultrafast"
              ? "border-ultrafast text-ultrafast"
              : "border-control text-muted"
          }`}
        >
          {armLabel(session.arm.arm_id)}
        </span>
      </div>
      <p className="mt-1 text-xs text-muted">
        {siteName(sites, session.site_id)} · {session.brief.event_id} ·{" "}
        {formatUtcDate(session.created_utc)}
      </p>
      <div className="mt-3 flex gap-3 text-ui">
        <Link
          to={`/s/${session.session_id}`}
          className="text-action underline-offset-2 hover:underline"
        >
          Open session
        </Link>
        <Link
          to={`/hero/${session.session_id}`}
          className="text-action underline-offset-2 hover:underline"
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
        <h1 className="text-title font-semibold">Breakline</h1>
        <p role="alert" className="mt-4 text-sm text-flooded">
          Failed to load the index: {error}
        </p>
      </div>
    );
  }

  if (index === null) {
    return (
      <div className="mx-auto max-w-6xl p-8">
        <h1 className="text-title font-semibold">Breakline</h1>
        <p className="mt-4 text-sm text-muted">Loading…</p>
      </div>
    );
  }

  const sessions = showcaseSessions(index);
  const { replay, search, pair } = resolveStory(index);
  const town = replay ? siteName(index.sites, replay.site_id) : "a town";

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6 p-8">
      <header>
        <h1 className="text-section font-bold text-action">Breakline</h1>
        <p className="mt-4 text-display font-bold tracking-tight">
          Can a flood wall protect {town}?
        </p>
        <p className="mt-3 text-section text-muted">
          AI proposes defences. A C++ simulator tests who stays dry and who
          faces more flooding.
        </p>
      </header>

      <nav aria-label="The story" className="border-y border-rule py-5">
        <ol className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          <StoryStep
            n={1}
            title="Flood replay"
            text="Watch a simulation of a real UK flood with no new defences."
            to={replay ? `/hero/${encodeURIComponent(replay.session_id)}` : null}
            cta="Replay the flood"
          />
          <StoryStep
            n={2}
            title="Search"
            text="See which AI proposals pass the simulator’s checks."
            to={search ? `/s/${encodeURIComponent(search.session_id)}` : null}
            cta={search ? `Explore ${methodLabel(search.arm.arm_id)}` : "Search"}
          />
          <StoryStep
            n={3}
            title="Race"
            text="Compare Ultra-fast and Standard against the same target."
            to={pair ? racePath(pair) : null}
            cta="Race models"
          />
          <StoryStep
            n={4}
            title="Evidence"
            text="Measured results, with their sources and limits."
            to="/evidence"
            cta="View evidence"
          />
        </ol>
      </nav>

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
    <li data-testid="story-step" className="flex flex-col items-start gap-2 text-ui">
      <span className="text-section font-semibold">
        {n} · {title}
      </span>
      <span className="mb-1 text-muted">{text}</span>
      {to !== null ? (
        <Link
          to={to}
          className={n === 1
            ? "mt-auto rounded-md bg-action px-4 py-2 font-bold text-bg hover:bg-text"
            : "mt-auto py-2 font-semibold text-action underline-offset-4 hover:underline"
          }
        >
          {cta} →
        </Link>
      ) : (
        <span className="mt-auto py-2 text-muted">{title} recording unavailable</span>
      )}
    </li>
  );
}
