// Serve a replay bundle for the smoke test. The product path is
// `web/public/replays` (exported showcase sessions, copied into dist by
// `build:replay`); until a showcase is committed, fall back to the recorded
// test fixture so CI still exercises the replay site.
import { cpSync, existsSync, rmSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const webRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const built = resolve(webRoot, "dist/replays");
const fixture = resolve(webRoot, "e2e/fixtures/replays");

if (!existsSync(resolve(built, "index.json"))) {
  if (!existsSync(resolve(fixture, "index.json"))) {
    console.error("no replay bundle: web/public/replays and the e2e fixture are both missing");
    process.exit(1);
  }
  rmSync(built, { recursive: true, force: true });
  cpSync(fixture, built, { recursive: true });
  console.log("using the e2e replay fixture (no showcase exported yet)");
}
