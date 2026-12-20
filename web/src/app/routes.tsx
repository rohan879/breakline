import { createHashRouter } from "react-router-dom";

import { HeroPage } from "./pages/HeroPage";
import { LandingPage } from "./pages/LandingPage";
import { NewSessionPage } from "./pages/NewSessionPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { RacePage } from "./pages/RacePage";
import { SessionPage } from "./pages/SessionPage";
import { EvidencePage } from "../evidence/EvidencePage";
import { Shell } from "./Shell";

export const router = createHashRouter([
  {
    element: <Shell />,
    children: [
      { path: "/", element: <LandingPage /> },
      { path: "/s/:sessionId", element: <SessionPage /> },
      { path: "/new/:siteId", element: <NewSessionPage /> },
      { path: "/race", element: <RacePage /> },
      { path: "/evidence", element: <EvidencePage /> },
      { path: "/hero/:sessionId", element: <HeroPage /> },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
