# Architecture

How Breakline is put together: the components, one optimisation round, the key decisions behind them, the event log, and how to run each mode.

## System overview

```mermaid
flowchart LR
  subgraph Offline["Offline (site build)"]
    EA[(EA LiDAR, outlines,<br/>hydrology, defences)] --> SB[site builder]
    OS[(OS OpenMap Local,<br/>Open UPRN)] --> SB
    SB --> SP[/sitepacks/&lt;site&gt;//]
  end
  subgraph Backend["Python backend (breakline package)"]
    API[FastAPI + SSE] --> SES[session loop]
    SES --> AI[AI layer]
    AI -->|OpenAI-compatible| FW[(Fireworks Ultra-fast)]
    AI -->|escalation| CL[(Claude via Anthropic API)]
    AI -->|brief and memo| NX[(Nexus Auto)]
    SES --> CMP[scheme compiler]
    CMP --> ENG[engine wrapper]
    ENG -->|ctypes, GIL released| K[[C++ kernel<br/>libbreakline_engine]]
    SES --> IMP[impacts, diagnostics,<br/>cost, score]
    SES --> ST[(var/sessions/&lt;id&gt;/<br/>events.jsonl, runs/*.blf.gz)]
    BASE[baselines] --> CMP
  end
  SP --> CMP
  SP --> IMP
  ST -->|export| RB[/web/public/replays//]
  subgraph Web["Web app"]
    UI[React UI] --> DS{DataSource}
    DS -->|live| API
    DS -->|replay| RB
  end
```

## One optimisation round

A round turns a brief into 16 checked schemes:

1. **Propose.** Four strategist prompts (direct, setback, targeted, explorer) go out in parallel, each asking for 4 schemes as JSON from the Fireworks Ultra-fast proposer. The prompts share a static cached prefix (system, site context, brief) so the model's throughput, not time to first token, dominates.
2. **Compile.** The 16 proposals are validated against the scheme grammar and compiled to terrain modifications on the 8 m grid.
3. **Simulate.** The 16 schemes are simulated in parallel on the 6-hour screening window (one thread per scheme; the C++ kernel releases the GIL).
4. **Score.** Impacts, cost, score and diagnostics are computed for each run against the brief's rules and budget.
5. **Emit.** Events and compressed frames are written; the UI animates the results. Failed schemes carry the reason they failed into the next round's prompt.
6. **Verify.** After the last round, the top schemes are re-simulated on the full 48-hour event window before they enter the shortlist.

Measured engine speed for step 3 (Bewdley, 16 schemes, screen window, 5 repetitions) is a median of **3.342 s** (p95 3.367 s) on a 12-core (24-thread) AMD Ryzen AI 9 HX PRO 370; the other machines tested range from 6.685 s to 15.611 s. The target was ≤ 3.0 s on an 8-core laptop, which was not met (claim C2, [BENCHMARKS.md](BENCHMARKS.md)). End-to-end round time is a target of ≤ 6 s with Ultra-fast (an estimated budget; the C3/C4 benchmark sessions were not run for this submission).

## Components

| Component | Path | Role |
|---|---|---|
| C++ kernel | `engine/` | Local-inertial shallow-water solver; built as `libbreakline_engine` |
| Engine wrapper | `breakline/engine/` | ctypes binding, per-scheme solver, parallel batch runner, frame codec |
| Scheme compiler | `breakline/schemes/` | Compiles defence elements to terrain modifications and diagnostics |
| Validation | `breakline/validation/` | `validate` (CSI against recorded outlines), `robust` (perturbations), `verify` |
| Site builder and site packs | `breakline/sites/`, `sitepacks/` | Fetches open data, builds terrain, channel, banks, buildings, events, defences and manifest |
| Impacts, diagnostics, cost, score | `breakline/impacts/` | Flooded buildings and properties, JRC damages, EA costs, score, brief constraints |
| Baselines | `breakline/baselines/` | Do nothing, EA as built, random search, NSGA-II, manual, one-shot |
| AI layer | `breakline/ai/` | Fireworks, Anthropic and Nexus clients, prompts, proposer, budget guard |
| Session loop and store | `breakline/session/` | Runs rounds, verifies, emits the event log, exports replays |
| HTTP API | `breakline/api/` | FastAPI REST endpoints and Server-Sent Events stream |
| Web app | `web/` | React UI, Canvas 2D map tiles, three.js 3D hero view, live and replay data sources |
| Benchmark harness | `breakline/bench/`, `bench/` | Runs benchmark configs and builds the summary and report |

## Key decisions

| Decision | Why | Rejected alternatives |
|---|---|---|
| **C++ local-inertial kernel called with ctypes**, one Python thread per scheme | Early tests matched LISFLOOD-FP on 99.8% of the footprint; ctypes needs no binding framework, and threads remove the OpenMP dependency | numba (slower, JIT warm-up), LISFLOOD-FP (too slow per run), GPU (hardware varies), pybind11/nanobind (more build complexity) |
| **8 m simulation grid**; 2 m terrain only for 3D rendering | Calibrated at 8 m; 4 m is roughly 8× slower | 2 m simulation (too slow for interactive search) |
| **Screening window 6 h, verification window 48 h** | 16 × 6 h keeps rounds interactive; the full window confirms the shortlist | Full 48 h everywhere (too slow) |
| **Constrained element grammar on precomputed bank alignments** (bank, setback, chainage range, crest), plus raw polylines for EA as built and manual drawing | Language models handle named alignments and numbers reliably; every proposal is compilable, comparable and searchable | Free-form coordinates from the model (frequent nonsense geometry) |
| **Four parallel strategists × four schemes per call** | Diversity, and long outputs let Ultra-fast throughput dominate | Sixteen single-scheme calls (latency bound, less diverse) |
| **Proposer: Fireworks DeepSeek V4.1 Flash Ultra-fast** with JSON-schema output | Guaranteed fast model; app traffic does not use the builders' Nexus allowance | Nexus `auto` for the hot loop (model not guaranteed, shares the coding allowance) |
| **Escalation to Claude Opus 5.5** after two failed rounds in a strategist slot; **Nexus Auto** for brief parsing and the engineer's memo | Deterministic, explainable use of a closed model; real in-product Nexus use with served-model badges | Relying on Nexus Auto to choose Claude for the loop |
| **Event log is the product record**: every session is `events.jsonl` plus binary frames; the UI renders only from events | Live and replay use identical data, so replay cannot be faked; `verify` re-simulates from the log | Separate demo assets |
| **Server-Sent Events** for live progress, plain REST for the rest | One-way stream suffices; simpler than WebSockets | WebSocket |
| **Vite + React + TypeScript; Canvas 2D for maps and tiles; three.js for 3D** | Animated tiles need cheap raster blits; no map-tile keys; 3D isolated in one component | MapLibre or deck.gl (tile services, heavier), Cesium |
| **Filesystem storage** under `var/`; site packs and replay bundles committed to git | No database to run; the demo reproduces offline | SQLite or Postgres |
| **Python 3.12, uv, FastAPI, pydantic v2, numpy, rasterio, shapely 2, pyproj, pymoo, openai and anthropic SDKs**; Node 22, npm | Mainstream, wheels on all platforms | conda, poetry |
| **Contracts defined once in `breakline/contracts.py`**; TypeScript types generated from them | One source of truth across the language boundary | Handwritten duplicate types |
| **Two sites**: Bewdley (primary) and Ironbridge (generalisation) | Shows the architecture is not hard-coded to one town without promising worldwide coverage | "Any town" builder as core scope |
| **EPSG:27700**, metres, heights in m above Ordnance Datum, money in GBP (2025 price base), time in seconds | One convention end to end | Mixed WGS84 |

## Data flow and event log

A live session writes `var/sessions/<session_id>/events.jsonl` and one compressed frame file per run under `runs/`. Every state change is an event: session start, round and LLM calls, each scheme's compile and simulation result, diagnostics, verification, escalation and completion. The event log records what was requested (`model_requested`) and what the provider reported serving (`model_served`).

`breakline export` turns a session into a replay bundle (event log, session metadata, frames, site files) under `web/public/replays/`. The web app's `DataSource` reads the same event types from either the live SSE stream or the replay bundle. `breakline verify <session>` re-simulates every logged run from the scheme and event inputs and compares the result with the logged numbers; it checks the simulation and scoring, not the model proposals.

## Run modes

| Mode | Command | Needs | Used for |
|---|---|---|---|
| Live | `uv run breakline serve` plus `npm --prefix web run dev` | `FIREWORKS_API_KEY`; optional `ANTHROPIC_API_KEY`, `NEXUS_API_KEY` | Development, recording sessions |
| Replay (static) | `npm --prefix web run build:replay`, served as static assets by Cloudflare Pages (`npx wrangler pages deploy web/dist`) | Nothing | Judges, video |
| Verify | `uv run breakline verify web/public/replays/sessions/<session>` | Built engine only | Proves logged results are real |
| Bench | `uv run breakline bench run bench/configs/ai_contribution.yaml` and `uv run breakline bench report` | Keys for AI arms; `report` needs none | Evidence tables |

## Repository layout

```text
engine/                     # C++ kernel
breakline/                  # Python package
├── contracts.py            # shared pydantic models
├── config.py               # environment settings
├── cli/                    # typer commands: sim, site, baseline, session, bench
├── engine/                 # solver binding, batch runner, frame codec
├── schemes/                # scheme compiler
├── validation/             # validate, robust, verify
├── sites/                  # site builder, sources, per-site config and area files
├── impacts/                # metrics, diagnostics, economics, score
├── baselines/              # reference, random search, NSGA-II, manual
├── ai/                     # clients, prompts, proposer, budget guard, Nexus features
├── session/                # session loop, store, replay export
├── api/                    # HTTP API and SSE
└── bench/                  # benchmark harness and report
sitepacks/<site_id>/        # committed site build outputs
bench/configs/, bench/results/   # benchmark configs and committed results
web/                        # React web app and committed replay bundles
tests/                      # pytest suite
scripts/                    # developer utilities
```

## Concurrency and performance

- The API is a single uvicorn process. One live session at a time runs the simulation pool (`min(16, cpu_count)` workers); a second concurrent session gets HTTP 409.
- LLM calls are async and gathered per round.
- Kernel memory per 8 m run is about 2 MB. Frames are quantised to uint8 at 5 cm steps and gzip-compressed.
- Engine speed measurements and the benchmark claims are in [BENCHMARKS.md](BENCHMARKS.md).
