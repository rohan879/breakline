import { Navigate, createHashRouter } from "react-router-dom";

import { EvidenceChapterRoute } from "../evidence/EvidenceChapter";
import { RaceChapterRoute } from "../race/RaceChapter";
import { SearchChapterRoute } from "../session/SearchChapter";
import { resolveStory } from "./landing";
import { FloodPage } from "./pages/FloodPage";
import { HeroPage } from "./pages/HeroPage";
import { LandingPage } from "./pages/LandingPage";
import { NewSessionPage } from "./pages/NewSessionPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { SitesPage } from "./pages/SitesPage";
import { Shell } from "./Shell";
import { loadIndex, useAsync, useSiteStore } from "./siteData";
import { EmptyState, Sheet } from "./ui";

/** Chapter 3 entry: the site's AI search recording (WEB §4 landing rule). */
function SearchChapter() {
  const siteId = useSiteStore((s) => s.siteId);
  const index = useAsync("index", loadIndex);
  if (index.kind !== "ready" || siteId === null) return null;
  const sub = { ...index.value, sessions: index.value.sessions.filter((s) => s.site_id === siteId) };
  const { search } = resolveStory(sub);
  if (!search) {
    return (
      <EmptyState title="No AI search recorded here" actions={[{ to: "/sites", label: "Choose another site" }]}>
        This site has no completed AI search recording yet.
      </EmptyState>
    );
  }
  return <Navigate replace to={`/s/${encodeURIComponent(search.session_id)}`} />;
}

export const router = createHashRouter([
  {
    element: <Shell />,
    children: [
      { path: "/", element: <LandingPage /> },
      { path: "/sites", element: <SitesPage /> },
      { path: "/flood", element: <FloodPage /> },
      {
        path: "/turn",
        element: (
          <EmptyState title="Your turn opens in the next build" actions={[{ to: "/flood", label: "Back to the flood" }]}>
            Drawing your own defence and simulating it is being rebuilt for this stage.
          </EmptyState>
        ),
      },
      { path: "/search", element: <SearchChapter /> },
      { path: "/s/:sessionId", element: <SearchChapterRoute /> },
      { path: "/new/:siteId", element: <Sheet><NewSessionPage /></Sheet> },
      { path: "/race", element: <RaceChapterRoute /> },
      { path: "/evidence", element: <EvidenceChapterRoute /> },
      { path: "/hero/:sessionId", element: <HeroPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
