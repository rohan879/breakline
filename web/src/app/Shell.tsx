import { useEffect } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { dataSource } from "../datasource";
import { StageHost } from "../stage/StageHost";
import { useStage } from "../stage/StageProvider";
import { routeLook, sessionInRoute } from "./chapters";
import { Footer } from "./Footer";
import { Header } from "./Header";
import { loadIndex, playableSites, storyFor, useSiteInfo, useSiteStore } from "./siteData";

/**
 * The town is the stage and never leaves the screen: one persistent canvas
 * behind every chapter, with the header, the chapter and the footer as glass
 * over it.
 */
export function Shell() {
  const { pathname, search } = useLocation();
  const look = routeLook(pathname);
  const siteId = useSiteStore((s) => s.siteId);
  const setSiteId = useSiteStore((s) => s.setSiteId);
  const site = useSiteInfo(siteId);
  const stage = useStage();

  // Which site is on stage: the session a route names, else the story site.
  const routeSession = sessionInRoute(pathname, search);
  useEffect(() => {
    let cancelled = false;
    const pick = routeSession
      ? dataSource.session(routeSession).then((s) => s.site_id)
      : siteId !== null
        ? Promise.resolve(siteId)
        : loadIndex().then((index) => {
            const sites = playableSites(index);
            const story = sites.map((s) => storyFor(index, s.site_id)).find(Boolean);
            return story?.site_id ?? sites[0]?.site_id ?? null;
          });
    pick
      .then((id) => {
        if (!cancelled && id !== null && id !== siteId) setSiteId(id);
      })
      .catch(() => {
        // The chapter shows its own error; the stage keeps its current site.
      });
    return () => {
      cancelled = true;
    };
  }, [routeSession, siteId, setSiteId]);

  // Each chapter has its camera shot; dense-glass views let the stage recede.
  useEffect(() => {
    if (stage === null) return;
    if (look.shot !== null) void stage.flyTo(look.shot);
    stage.setDim(look.dim);
  }, [stage, look.shot, look.dim]);

  const siteName = site.kind === "ready" ? site.value.summary.name : null;
  return (
    <>
      <StageHost siteId={siteId} siteName={siteName} paused={pathname.startsWith("/hero/")} />
      {/* L1 veil: scrims that seat the header and footer type on the stage. */}
      <div className="pointer-events-none fixed inset-x-0 top-0 z-[5] h-44 bg-gradient-to-b from-abyss/70 to-transparent" />
      <div className="pointer-events-none fixed inset-x-0 bottom-0 z-[5] h-32 bg-gradient-to-t from-abyss/75 to-transparent" />
      <div className="pointer-events-none fixed inset-0 z-10 flex flex-col">
        <Header chapter={look.chapter} site={look.siteInHeader && site.kind === "ready" ? site.value : null} />
        <main className="relative min-h-0 flex-1">
          <Outlet />
        </main>
        <Footer siteId={siteId} />
      </div>
    </>
  );
}
