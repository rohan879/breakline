import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";

import { DISCLAIMER } from "../content/disclaimer";
import { dataSource } from "../datasource";
import { attributionRoute, loadAttribution } from "./attribution";

export function Footer() {
  const { pathname, search } = useLocation();
  const [lines, setLines] = useState<string[]>([]);

  useEffect(() => {
    let cancelled = false;
    loadAttribution(dataSource, attributionRoute(pathname, search))
      .then((loaded) => {
        if (!cancelled) {
          setLines(loaded);
        }
      })
      .catch(() => {
        // Attribution stays at the placeholder if the index cannot be read.
      });
    return () => {
      cancelled = true;
    };
  }, [pathname, search]);

  return (
    <footer className="border-t border-rule px-6 py-2 text-caption text-muted">
      <p>{DISCLAIMER}</p>
      <p aria-label="Attribution" className="mt-1">
        {lines.length === 0
          ? "Attribution: —"
          : `Attribution: ${lines.join(" · ")}`}
      </p>
    </footer>
  );
}
