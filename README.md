# Breakline

Breakline lets a flood engineer test a defence idea against a real recorded flood in two seconds instead of waiting for a full model run, and shows who stays dry, what it costs and why it fails. Ask "protect these properties, within this budget, without making flooding worse elsewhere" for a real town that really flooded — Bewdley on the River Severn — and watch an AI propose 16 defence schemes at a time while a C++ flood simulator checks every one against the real flood, in seconds. Every scheme gets a verdict, a reason and a cost, and the shortlist goes to an accredited model and a qualified engineer.

![Breakline landing page: a 3D view of Bewdley on the River Severn under a dark sky, with the question "When the Severn rises, which homes stay dry?", a "Checked against the recorded flood" badge and buttons "Enter Bewdley" and "Choose a site".](media/breakline.jpg)

**Live replay site:** [breakline-flood.pages.dev](https://breakline-flood.pages.dev) — no install, no keys · **Video:** [VIDEO_URL](VIDEO_URL)

## Key results

From the committed result files in `bench/results/` (`uv run breakline bench report` rebuilds `bench/results/summary.json` and `REPORT.md` from them):

| Result | Value | Overlay |
|---|---|---|
| Simulation speed, Bewdley screen window, 16 schemes in parallel | median **3.34 s** wall time for the batch of 16 (16 workers, 5 repetitions; p95 3.37 s) on a 24-core AMD Ryzen AI 9 HX PRO 370 | |
| Solver parity, 16 compiled schemes on Bewdley November 2000 | Wet-extent IoU **0.9989–1.0000** (median 0.9995, target ≥ 0.99) against LISFLOOD-FP 8.1.0; mean depth difference 1.9 mm (range 0.6–2.7 mm) | |
| Validation, Bewdley November 2000 (full event window) | CSI **0.8260** (hit rate 0.9834, false-alarm ratio 0.1623; a flat plane scores 0.853); threshold 0.60 | <img src="web/public/evidence/validation_bewdley_nov2000.png" width="220" alt="Validation overlay for Bewdley, November 2000: green cells are flooded by both the simulation and the recorded outline (hit), red cells are flooded by the simulation only (false alarm), and blue cells are in the recorded outline but not flooded by the simulation (missed); CSI 0.8260."> |
| Validation, Bewdley October 1998 | CSI 0.6314 | |
| Validation, Ironbridge November 2000 | CSI 0.5165 — below the 0.60 threshold, so Ironbridge is shown as not validated | |
| What the AI found, showcase brief (Bewdley, November 2000, £15M, three priority areas, no newly flooded properties) | Ultra-fast: **1 feasible of 46 simulated**, protecting 0 properties · Standard: **0 feasible of 51** | |
| Cost calibration, Environment Agency all-assets scheme (November 2000) | £20.1M computed vs £29M reference | |

The full claims C1–C7, the tables behind them and the commands to rerun them are in [BENCHMARKS.md](BENCHMARKS.md); the method, validation framing and limitations are in [SCIENCE.md](SCIENCE.md). The team-run trial (C7) was cancelled with no participants and is reported as not measured.

## Quick start

### Replay: no keys, no backend

Needs Node.js 22.

```sh
git clone https://github.com/rohan879/breakline.git && cd breakline
npm --prefix web ci
npm --prefix web run build:replay
npm --prefix web run preview:replay  # then open http://localhost:4173
```

The replay site plays recorded sessions: the November 2000 flood, an AI search, the Ultra-fast against Standard race, and the Evidence page. It needs no API key and makes no network calls.

### Live: the AI proposes, the simulator checks

Needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.12), a C++ compiler (GCC 11 or later, or Clang 14 or later), CMake 3.24 or later, and Node.js 22.

```sh
uv sync
cmake -S engine -B build/engine -DCMAKE_BUILD_TYPE=Release
cmake --build build/engine -j
npm --prefix web ci
cp .env.example .env    # set FIREWORKS_API_KEY for AI search
uv run breakline site check bewdley
uv run breakline serve  # API on http://localhost:8000
```

In a second terminal:

```sh
npm --prefix web run dev  # then open http://localhost:5173
```

Live AI search needs a Fireworks API key (`FIREWORKS_API_KEY`). Brief parsing and the engineer's memo use Nexus Auto when `NEXUS_API_KEY` is set; escalation to Claude uses `ANTHROPIC_API_KEY`. Without keys the replay site and the sandbox still work. In the recorded showcase sessions neither escalation nor the memo was exercised: both escalation calls failed because `ANTHROPIC_API_KEY` was not set, and both sessions ended with no memo.

Tests: `uv run pytest -q` and `npm --prefix web test`.

## What you can do

The app is a five-chapter story over one persistent 3D stage of the town.

1. **The flood** — the do-nothing flood replays over Bewdley in 24 s, with the buildings it reaches and when, against the recorded flood outline.
2. **Your turn** — strengthen the existing Environment Agency defence lines (raise a crest) or draw a new wall or embankment on the terrain, then run the real flood on it. The verdict says which homes stay dry, which flood instead, and which brief rules the scheme breaks.

   ![Your turn on the replay site: a recorded AI proposal using the Beales Corner and Severnside defence lines. Buildings that stay dry are green and buildings flooded instead are coral; the card reads "107 stay dry. 22 flood instead." and "Fails your brief: no new flooding allowed, over the £15M budget".](media/turn-result.jpg)

3. **AI search** — set a brief (budget, priority areas, maximum newly flooded properties, maximum downstream rise) and watch the AI propose 16 schemes per round for up to 8 rounds. Each tile shows a verdict and the top reason it failed; the best feasible scheme and its provenance open in "Under the hood".
4. **Race** — the same brief and the same clock: Ultra-fast against Standard. The target is the lower of the two best feasible scores.
5. **Evidence** — does the simulator reproduce the recorded flood; does the 6 h screening run agree with the full 48 h run; how long one flood takes; what the AI actually found; and the batch speed, robustness and cost benchmarks once their run completes. Every number links to its source file in this repository.

   ![Evidence chapter: a plan view of Bewdley with the simulated maximum flood extent in blue and the recorded November 2000 outline as a white dashed line, beside cards for CSI 0.83 (with the flat-plane caveat), the 6 h against 48 h check, the 1.69 s median simulation time and what the AI found: 1 of 46, 0 of 51 and 31 of 128.](media/evidence.jpg)

## Screening disclaimer

Breakline is a screening tool for early options appraisal. It is not for design or certification; results need confirmation by an accredited hydraulic model and a qualified engineer. Costs are screening estimates (±50%). The simulator uses an 8 m grid, a local-inertial solver and open data; its limitations are set out in [SCIENCE.md](SCIENCE.md).

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — components, the one-round pipeline, key decisions, run modes
- [SCIENCE.md](SCIENCE.md) — method, validation, robustness, limitations
- [BENCHMARKS.md](BENCHMARKS.md) — claims C1–C7, tables and rerun commands
- [DATA.md](DATA.md) — every data source with URL, licence and attribution, and how to add a town
- [NEXUS.md](NEXUS.md) — how the team used Nexus, and the models the product calls
- [LICENSE](LICENSE) — MIT

## Data and attribution

Breakline uses open data: Environment Agency LiDAR, recorded flood outlines, hydrology and defences; Ordnance Survey building footprints and UPRNs; JRC depth-damage curves; Environment Agency cost reports; OpenStreetMap for the visual scenery. Each source, its licence and its attribution text are listed in [DATA.md](DATA.md).

Contains Environment Agency information © Environment Agency and/or database right. Contains OS data © Crown copyright and database right 2026. © OpenStreetMap contributors. © European Union, 2017, JRC.
