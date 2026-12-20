import { Link, NavLink } from "react-router-dom";

import { CHAPTERS } from "./chapters";
import type { SiteInfo } from "./siteData";

/** Plain-language validation badge; the CSI is one hover away (decision 1). */
export function ValidationBadge({ site, long = false }: { site: SiteInfo; long?: boolean }) {
  const { summary, event } = site;
  const csi = summary.csi === null ? "" : `CSI ${summary.csi.toFixed(2)} against the ${event.label} outline. `;
  if (summary.validated) {
    return (
      <span
        title={`${csi}CSI is the share of the flooded area that the simulation and the recorded outline agree on. Details in Evidence.`}
        className="inline-flex items-center gap-1 rounded-full border border-kept/60 px-2.5 py-0.5 text-label text-kept"
      >
        ✓ {long ? `Validated against the recorded ${event.label} flood` : "Validated against the recorded flood"}
      </span>
    );
  }
  return (
    <span
      title={`${csi}Below the validation threshold. Details in Evidence.`}
      className="inline-flex items-center gap-1 rounded-full border border-flooded/60 px-2.5 py-0.5 text-label text-flooded"
    >
      ✕ Not validated{long ? " · results describe the simulation only" : ""}
    </span>
  );
}

export function Header({ chapter, site }: { chapter: number | null; site: SiteInfo | null }) {
  return (
    <header className="relative z-20 flex items-center justify-between px-12 pt-7">
      <div className="pointer-events-auto flex items-center gap-5">
        <Link to="/" className="font-display text-[2.25rem] leading-none italic">
          Breakline
        </Link>
        {site && (
          <>
            <span className="text-ui text-paper/90">
              {site.summary.name} · {site.summary.river} · {site.event.label}
            </span>
            <ValidationBadge site={site} />
          </>
        )}
      </div>
      <nav aria-label="Chapters" className="glass pointer-events-auto flex gap-1 rounded-full p-1.5">
        {CHAPTERS.map((c) => {
          const active = c.n === chapter;
          return (
            <NavLink
              key={c.n}
              to={c.path}
              aria-current={active ? "step" : undefined}
              className={`flex items-center gap-2 rounded-full px-4 py-2.5 text-ui font-medium transition-colors duration-300 ${
                active ? "bg-lumen/12 text-paper shadow-[inset_0_0_0_1px_rgb(143_243_255/0.35)]" : "text-paper/85 hover:text-paper"
              }`}
            >
              {active ? (
                <span aria-hidden className="size-1.5 rounded-full bg-lumen" />
              ) : (
                <span className="text-label text-fog">{c.n}</span>
              )}
              {c.label}
            </NavLink>
          );
        })}
      </nav>
    </header>
  );
}
