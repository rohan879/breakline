import { describe, expect, it } from "vitest";

import { routeLook, sessionInRoute } from "./chapters";

describe("routeLook", () => {
  it("maps the journey and old deep links onto chapters and shots", () => {
    expect(routeLook("/")).toMatchObject({ chapter: null, shot: "arrival" });
    expect(routeLook("/flood")).toMatchObject({ chapter: 1, shot: "flood" });
    expect(routeLook("/turn")).toMatchObject({ chapter: 2, shot: "sandbox" });
    // Chapters 3–5 move the camera themselves.
    expect(routeLook("/s/abc")).toMatchObject({ chapter: 3, shot: null });
    expect(routeLook("/new/bewdley")).toMatchObject({ chapter: 3, shot: "search" });
    expect(routeLook("/race")).toMatchObject({ chapter: 4, shot: null });
    expect(routeLook("/evidence")).toMatchObject({ chapter: 5, shot: null });
    expect(routeLook("/hero/abc")).toMatchObject({ chapter: 1 });
  });
  it("lets the stage recede on the site picker", () => {
    expect(routeLook("/sites").dim).toBeGreaterThan(0);
    expect(routeLook("/sites").siteInHeader).toBe(false);
  });
});

describe("sessionInRoute", () => {
  it("finds the session a route names", () => {
    expect(sessionInRoute("/s/a%20b", "")).toBe("a b");
    expect(sessionInRoute("/hero/x", "?run=y")).toBe("x");
    expect(sessionInRoute("/race", "?a=p&b=q")).toBe("p");
    expect(sessionInRoute("/flood", "")).toBeNull();
  });
});
