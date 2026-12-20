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

  // Headless Chrome builds the stage on a software GPU: allow it time.
  test.setTimeout(300_000);
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: /which homes stay dry\?/ }),
  ).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("stage").locator("canvas")).toHaveCount(1);

  const footer = page.getByRole("contentinfo");
  await expect(footer).toContainText(
    "Contains Environment Agency information © Environment Agency and/or database right",
  );
  await expect(footer).toContainText(
    "Contains OS data © Crown copyright and database right 2026",
  );
  await expect(footer).toContainText("Not for design or certification");

  // Chapter 1: the do-nothing flood plays on the stage; End jumps to the climax.
  await page.getByRole("link", { name: /^Enter / }).click();
  await expect(page).toHaveURL(/#\/flood$/);
  const time = page.getByRole("slider", { name: "Flood time" });
  await expect(page.getByRole("button", { name: /Play|Pause/ })).toBeEnabled({ timeout: 60_000 });
  await time.focus();
  await time.press("End");
  await expect(page.getByRole("heading", { name: /properties flood\.$/ })).toBeVisible({ timeout: 30_000 });

  // The stage persists across chapters: still one canvas after the move.
  await page.getByRole("navigation", { name: "Chapters" }).getByRole("link", { name: /AI search/ }).click();
  await expect(page).toHaveURL(/#\/s\//);
  await expect(page.getByTestId("stage").locator("canvas")).toHaveCount(1);
  // Chapter 3: the recorded search, skipped to its end, then its grid of proposals.
  const skip = page.getByRole("button", { name: "Skip to end" });
  if (await skip.isVisible({ timeout: 30_000 }).catch(() => false)) await skip.click();
  await expect(page.getByTestId("search-headline")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("round-strip")).toBeVisible();
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "Grid" }).click();
  await expect(page.getByTestId("search-grid").getByTestId("grid-tile").first()).toBeVisible();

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
  await page.getByRole("navigation", { name: "Chapters" }).getByRole("link", { name: /Race/ }).click();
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
