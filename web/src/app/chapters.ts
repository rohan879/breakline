import type { ShotName } from "../stage/types";

export interface Chapter {
  n: number;
  label: string;
  path: string;
}

/** The journey: five chapters on one stage. */
export const CHAPTERS: readonly Chapter[] = [
  { n: 1, label: "The flood", path: "/flood" },
  { n: 2, label: "Your turn", path: "/turn" },
  { n: 3, label: "AI search", path: "/search" },
  { n: 4, label: "Race", path: "/race" },
  { n: 5, label: "Evidence", path: "/evidence" },
];

export interface RouteLook {
  /** Active chapter number, or null outside the five chapters. */
  chapter: number | null;
  /** Camera shot the Shell flies to; null when the chapter moves the camera itself. */
  shot: ShotName | null;
  /** How far the stage recedes (0..1). */
  dim: number;
  /** Show site, river, event and validation in the header. */
  siteInHeader: boolean;
}

/** Chapter, camera shot and stage dim for a route; old deep links map onto chapters. */
export function routeLook(pathname: string): RouteLook {
  const p = pathname.replace(/\/+$/, "") || "/";
  if (p === "/") return { chapter: null, shot: "arrival", dim: 0, siteInHeader: true };
  if (p === "/sites") return { chapter: null, shot: "arrival", dim: 0.55, siteInHeader: false };
  if (p.startsWith("/flood")) return { chapter: 1, shot: "flood", dim: 0, siteInHeader: true };
  if (p.startsWith("/turn")) return { chapter: 2, shot: "sandbox", dim: 0, siteInHeader: true };
  // Chapters 3–5 fly the camera with their own storyboard timings.
  if (p.startsWith("/search") || p.startsWith("/s/")) return { chapter: 3, shot: null, dim: 0, siteInHeader: true };
  if (p.startsWith("/new/")) return { chapter: 3, shot: "search", dim: 0.6, siteInHeader: true };
  if (p.startsWith("/race")) return { chapter: 4, shot: null, dim: 0, siteInHeader: true };
  if (p.startsWith("/evidence")) return { chapter: 5, shot: null, dim: 0, siteInHeader: true };
  if (p.startsWith("/hero/")) return { chapter: 1, shot: "flood", dim: 0, siteInHeader: false };
  return { chapter: null, shot: "arrival", dim: 0.55, siteInHeader: true };
}

/** Session ID in a route that names one (`/s/:id`, `/hero/:id`, `/race?a=`). */
export function sessionInRoute(pathname: string, search: string): string | null {
  const m = /^\/(?:s|hero)\/([^/?#]+)/.exec(pathname);
  if (m) return decodeURIComponent(m[1]!);
  if (pathname.startsWith("/race")) return new URLSearchParams(search).get("a");
  return null;
}
