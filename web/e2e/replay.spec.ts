import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

/** Whether the staged replay bundle carries a recorded race pair (WEB §4.5). */
function hasRacePair(): boolean {
  try {
    const path = fileURLToPath(
      new URL("../dist/replays/index.json", import.meta.url),
    );
    const index = JSON.parse(readFileSync(path, "utf8")) as {
      sessions?: Array<{ title?: string }>;
    };
    const titled = (index.sessions ?? []).filter((session) =>
      /race:\S+/.test(session.title ?? ""),
    );
    return titled.length === 2;
  } catch {
    return false;
  }
}

test("replay site plays the first showcase session with no backend", async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  const apiRequests: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") {
      consoleErrors.push(message.text());
    }
  });
  page.on("pageerror", (error) => {
    consoleErrors.push(error.message);
  });
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/")) {
      apiRequests.push(request.url());
    }
  });

  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Breakline" }),
  ).toBeVisible();

  const story = page.getByTestId("story-step");
  await expect(story).toHaveCount(4);
  await expect(story.nth(0)).toContainText("Flood replay");
  await expect(story.nth(1)).toContainText("Search");
  await expect(story.nth(2)).toContainText("Race");
  await expect(story.nth(3)).toContainText("Evidence");

  const footer = page.getByRole("contentinfo");
  await expect(footer).toContainText(
    "Contains Environment Agency information © Environment Agency and/or database right",
  );
  await expect(footer).toContainText(
    "Contains OS data © Crown copyright and database right 2026",
  );
  await expect(footer).toContainText("Not for design or certification");

  const firstSession = page.getByTestId("showcase-session").first();
  await expect(firstSession).toBeVisible();
  await firstSession.getByRole("link").first().click();

  await expect(page).toHaveURL(/#\/s\//);
  await page.getByRole("button", { name: "∞" }).click();

  await expect(page.locator(".recharts-line-dots circle").first()).toBeVisible();
  await expect(page.getByText("No feasible scheme yet")).toHaveCount(0);

  const previousRound = page.getByRole("button", { name: "Previous round" });
  while (await previousRound.isEnabled()) {
    await previousRound.click();
  }
  await expect(page.getByText("Round 1 of 8").first()).toBeVisible();
  await expect(
    page.getByTestId("wall-grid").getByTestId("wall-tile"),
  ).toHaveCount(16);

  expect(apiRequests).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test("race view replays the recorded pair from the landing link", async ({
  page,
}) => {
  test.skip(!hasRacePair(), "no race pair in the staged replay bundle");
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") {
      consoleErrors.push(message.text());
    }
  });
  page.on("pageerror", (error) => {
    consoleErrors.push(error.message);
  });

  await page.goto("/");
  await page.getByTestId("story-step").nth(2).getByRole("link").click();
  await expect(page).toHaveURL(/#\/race\?a=.+&b=.+/);
  await page.getByRole("button", { name: "∞" }).click();

  await expect(page.getByTestId("race-mini-wall")).toHaveCount(2);
  await expect(page.getByTestId("race-clock")).toHaveCount(2);
  await expect(page.getByTestId("race-summary")).toHaveText(
    /reached at|no feasible run in either session/,
  );
  await expect(page.getByTestId("race-best").first()).not.toHaveText("—");
  expect(consoleErrors).toEqual([]);
});
