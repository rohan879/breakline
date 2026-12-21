import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";

import { DISCLAIMER } from "../content/disclaimer";
import { dataSource } from "../datasource";
import { attributionRoute, loadAttribution } from "./attribution";

/** Screening disclaimer and the attribution of the site on stage (index union before one is known). */
export function Footer({ siteId }: { siteId: string | null }) {
  const { pathname, search } = useLocation();
  const [lines, setLines] = useState<string[]>([]);

  useEffect(() => {
    let cancelled = false;
    const route = siteId === null ? attributionRoute(pathname, search) : { kind: "site" as const, siteId };
    loadAttribution(dataSource, route)
      .then((loaded) => {
        if (!cancelled) setLines(loaded);
      })
      .catch(() => {
        // Attribution stays at the placeholder if the index cannot be read.
      });
    return () => {
      cancelled = true;
    };
  }, [pathname, search, siteId]);

  return (
    // `relative` keeps the footer above chapter overlays (e.g. the Evidence scrim).
    <footer className="relative px-12 pt-2 pb-5 text-[0.8125rem] leading-[1.4] text-mist [text-shadow:0_1px_8px_rgb(4_18_26/0.9)]">
      <p>{DISCLAIMER}</p>
      <p aria-label="Attribution">{lines.length === 0 ? "Attribution: —" : lines.join(" · ")}</p>
    </footer>
  );
}
