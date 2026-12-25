# Benchmarks and claims

What Breakline claims, what the committed results show, and how to reproduce them. Every number below comes from `bench/results/summary.json` and `bench/results/REPORT.md`, which `uv run breakline bench report` regenerates from the committed result files in `bench/results/`. Where the generated report says "pending", that benchmark was not run, and this page says "not measured for this submission". The report was generated at `2026-12-21T01:36:08Z`.

## Claims C1–C7

| Claim | Holds | Numbers |
|---|---|---|
| **C1** The simulator reproduces the recorded November 2000 flood at Bewdley (CSI ≥ 0.60) | **yes** | bewdley nov2000 full CSI 0.8260 (threshold 0.60) |
| **C2** 16 schemes are simulated in ≤ 3 s on an 8-core laptop | **no** | best 16× screen median 3.342 s on nixos (AMD Ryzen AI 9 HX PRO 370 w/ Radeon 890M, 12 cores, 24 threads); target ≤ 3.0 s |
| **C3** With simulator feedback, the AI finds better feasible schemes than random search and NSGA-II at the same 128-simulation budget | **not measured for this submission** | the 3-seed benchmark was not run before submission |
| **C4** Ultra-fast reaches the same score ≥ 2× sooner than standard Fireworks and ≥ 3× sooner than Claude Opus 5.5 | **not measured for this submission** | the 3-seed benchmark was not run before submission |
| **C5** Every number on screen is re-simulated by `breakline verify` from committed logs | **yes** | 4 verification reports, 0 mismatches (every session in the published replay) |
| **C6** The top schemes keep their rank under roughness, bed and inflow uncertainty (robustness share reported) | **not measured for this submission** | the 3-seed benchmark was not run before submission |
| **C7** In a team-run trial (two team members, not practising flood engineers), Breakline found an equal or better full-window-verified scheme with less active human time than manual exploration with the same simulator | **not measured** | not measured |

C3, C4 and C6 are marked not measured for this submission because the 3-seed benchmark was not run before submission. C5 holds: every session in the published replay was re-simulated with 0 mismatches. C7 is not measured because the trial was cancelled. The single-seed showcase sessions are reported below as observations, not as benchmark results.

## C1: validation against recorded floods

`breakline validate <site>` simulates the event with no scheme and compares the maximum wet extent (depth ≥ 0.10 m) with the Environment Agency recorded flood outline, excluding channel cells. CSI is the intersection-over-union of wet and recorded cells; hit rate, false-alarm ratio and bias decompose it. The **plane** column is a sloping-plane baseline fitted to the gauge level with no flow model: it wets cells where a flat water surface exceeds the ground.

| Site | Event | Window | CSI | Hit rate | FAR | Bias | Gauge peak error (m) | Mass error (%) | Plane CSI |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| bewdley | nov2000 | full | 0.8260 | 0.9834 | 0.1623 | 1.1739 | 0.4480 | 0.0002 | 0.8529 |
| bewdley | nov2000 | screen | 0.8260 | 0.9834 | 0.1623 | 1.1739 | 0.4479 | 0.0249 | 0.8529 |
| bewdley | oct1998 | full | 0.6314 | 0.7820 | 0.2337 | 1.0206 | 0.6115 | 0.0001 | 0.6067 |
| bewdley | oct1998 | screen | 0.6314 | 0.7820 | 0.2337 | 1.0206 | 0.6115 | 0.0095 | 0.6067 |
| ironbridge | nov2000 | full | 0.5165 | 0.9165 | 0.4580 | 1.6908 | none | 0.0001 | 0.5782 |
| ironbridge | nov2000 | screen | 0.5165 | 0.9165 | 0.4580 | 1.6908 | none | 0.0158 | 0.5782 |

The November 2000 Bewdley event passes the CSI ≥ 0.60 rule. The flat plane scores slightly higher on November 2000, so the outline match shows the terrain and levels are about right, not that the flow dynamics are skilful; the hydraulic checks below and [SCIENCE.md](SCIENCE.md) explain what the plane cannot represent. Ironbridge is below the threshold and is shown as not validated.

### Hydraulic checks

| Check | Event | Value | Reference | Note |
|---|---|---:|---:|---|
| ea_before_2010_protected_registered_screen | nov2000 | 0 | 174 | screen window; asset 164677 registered crest 22.30 m overtopped by 0.51 m; Severnside N+S protected 0 of 81; newly flooded 48 (27 in Load Street); 0/174 protected, not consistent |
| ea_before_2010_protected_override_screen | nov2000 | 81 | 174 | screen window; assumption: demountable panels on asset 164677 wall raise crest 22.30 to 23.30 m; Severnside N+S protected 81 of 81; newly flooded 21; Severnside fully dry from 22.78 m (0.52 m margin); 81/174 = 0.47, just outside the factor-2 band (87–348) because the 8 m areas undercount |
| ea_all_assets_protected_override_screen | nov2000 | 107 | 174 | screen window; all 17 EA assets with asset 164677 crest override 23.30 m; Severnside N+S protected 81 of 81; newly flooded 22 |
| ea_before_2010_protected_registered_full | nov2000 | 0 | 174 | full window; asset 164677 registered crest 22.30 m overtopped by 0.51 m; Severnside N+S protected 0 of 81; newly flooded 48 (27 in Load Street); 0/174 protected, not consistent |
| ea_before_2010_protected_override_full | nov2000 | 81 | 174 | full window; assumption: demountable panels on asset 164677 wall raise crest 22.30 to 23.30 m; Severnside N+S protected 81 of 81; newly flooded 21; Severnside fully dry from 22.78 m (0.52 m margin); 81/174 = 0.47, just outside the factor-2 band (87–348) because the 8 m areas undercount |
| ea_all_assets_protected_override_full | nov2000 | 107 | 174 | full window; all 17 EA assets with asset 164677 crest override 23.30 m; Severnside N+S protected 81 of 81; newly flooded 22 |
| model_gauge_peak_error_nov2000 | nov2000 | 0.448 | 0.0 | model gauge peak is +0.45 m high on nov2000; the 22.30 m registered crest is the fixed wall the demountable panels stand on and stays overtopped by 0.27 m even when calibration cuts the gauge error to +0.07 m, so the gauge overestimate is not the cause (inference) |

## C2: engine speed

16 schemes simulated in parallel on the Bewdley screen window, 5 repetitions per host. Hardware is stated for every timing.

| Site | CPU | Logical CPUs | n | Window | Median (s) | p95 (s) |
|---|---|---:|---:|---|---:|---:|
| bewdley | Apple M1 Pro | 8 | 16 | screen | 10.433 | 11.019 |
| bewdley | Intel(R) Core(TM) Ultra 9 285H | 16 | 16 | screen | 6.685 | 7.409 |
| bewdley | Apple M1 | 8 | 16 | screen | 15.611 | 17.082 |
| bewdley | AMD Ryzen AI 9 HX PRO 370 w/ Radeon 890M | 24 | 16 | screen | 3.342 | 3.367 |

The target was a median ≤ 3.0 s on an 8-core laptop. The fastest host tested (12 cores, 24 threads) reached 3.342 s; the two 8-core machines reached 10.433 s and 15.611 s. C2 does not hold.

## C3: AI contribution

C3: **not measured for this submission.** The 3-seed benchmark was not run before submission, so there is no result for C3.

C3 rule: ultrafast beats an arm on a brief when its median `best@128` over 3 seeds is greater, it wins at least 2 of the 3 same-seed pairs, and its median `verified_best` (full window) is also greater. A screening win that does not hold on the full window is reported as "screening only" and does not count. No p-values are reported: 3 seeds is small.

### Showcase sessions (one seed, not the benchmark)

On brief B1 (Bewdley, November 2000, £15M, three priority areas, no newly flooded properties), the recorded single-seed sessions show:

| Session | Arm | Feasible screen schemes | Best feasible scheme |
|---|---|---:|---|
| `40173eee9c7949c19112828ee19f51ec` | Ultra-fast | 1 of 46 simulated | protects 0 properties |
| `20bfd24361184d9489a510dbcd681bf0` | Standard | 0 of 51 simulated | none |
| `bewdley-random-20261219T065245-6d4d` | Random search | 31 of 128 simulated | protects 1 property |
| `bewdley-nsga-20261219T051117-fe58` | NSGA-II | 73 of 128 simulated | protects 0 properties |

These are one seed each, with different simulated counts for the AI arms because proposals that fail validation or compilation are not refilled. They are reported as observations and do not decide C3.

### Historical comparison (excluded from C3 and C4)

An earlier version of brief B2 (November 2000 with 30% uplift) gave no protection in preliminary checks. Its seed 0 results, recorded before the brief was replaced, were: random 72 feasible with best screen score -0.0754 and best full-window score -0.0613; NSGA-II 118 feasible with best screen score -0.0637 and best full-window score -0.0637. The original raw sessions were unavailable in this checkout, so these figures are excluded from C3 and C4. The replacement B2 uses October 1998 with the same 30% uplift, £20m budget, four priority areas and safety limits; the replacement was chosen by a fixed rule and its selection runs do not count as formal evidence.

## C4: speed

C4: **not measured for this submission.** The 3-seed speed benchmark was not run before submission.

Target: `best - 0.1 * abs(best)` using the highest feasible B1 `best@128`. C4 rule: `speedup(X) = median time_to_target(X) / median time_to_target(ultrafast)`; a censored median is +inf and is reported as a lower bound using the session length. C4 holds when speedup(standard) ≥ 2 and speedup(frontier) ≥ 3.

LLM microbenchmark: not measured for this submission.

## C5: verification

C5: **yes.** Every session in the published replay (`web/public/replays/sessions/`) was re-simulated by `breakline verify`: 4 reports, 520 runs, 0 mismatches (`bench/results/verify_<session>.json`).

| Session | Runs | Mismatches |
|---|---:|---:|
| `20bfd24361184d9489a510dbcd681bf0` (B1, Standard) | 130 | 0 |
| `40173eee9c7949c19112828ee19f51ec` (B1, Ultra-fast) | 122 | 0 |
| `bewdley-random-20261219T065245-6d4d` (B1, random search) | 134 | 0 |
| `e21ce98c96c34dc18129135f473a628b` (Ironbridge, Ultra-fast) | 134 | 0 |

`breakline verify` re-simulates every run in a session and compares the logged metrics and diagnostics. LLM outputs cannot be regenerated exactly, so verification covers the simulation and scoring of every logged scheme, not the proposals.

## C6: robustness

C6: **not measured for this submission.** The 3-seed benchmark was not run before submission.

`breakline robust` reruns the top schemes under roughness, bed and inflow perturbations.

## Cost

Cost calibration: the screening cost model prices all of Bewdley's Environment Agency defence assets at £20,100,000 (urban riverside factor 6.0) against an out-turn cost of £29,000,000. That is 31% low, inside the ±35% tolerance. LLM cost by arm: not measured for this submission.

## C7: user-value trial

The team-run trial was **cancelled on 20 December** because no participants were available (`bench/user_value/status.json`: status "not measured", 0 participants). No time or quality comparison was made, and no time saving can be inferred.

C7: **not measured**

The claim was worded for a small workflow experiment run by the team: participants would have been team members, not practising flood engineers, and both arms would have used the same Breakline simulator and scoring. It would therefore have measured the effort of searching for a layout, not a conventional engineering appraisal or a professional productivity gain. The protocol is retained in the repository history for reproducibility.

## How to rerun

The engine must be built first (`cmake -S engine -B build/engine -DCMAKE_BUILD_TYPE=Release && cmake --build build/engine -j`).

```sh
# Run every missing benchmark cell and store frame-free sessions (resumable).
# Needs FIREWORKS_API_KEY, ANTHROPIC_API_KEY and NEXUS_API_KEY for the AI arms.
uv run breakline bench run bench/configs/ai_contribution.yaml

# Rebuild summary.json, REPORT.md and the Evidence page summary from committed files. Needs no keys.
uv run breakline bench report

# Re-simulate every run in a session or replay and write the verification result.
uv run breakline verify web/public/replays/sessions/<session> --out bench/results/verify_<session>.json
```

The benchmark config `bench/configs/ai_contribution.yaml` defines the briefs, arms, seeds and 8 rounds × 16 schemes = 128 simulations per session.

## Reproducibility

Generated by `uv run breakline bench report` from committed files. Running it twice on the same committed files gives identical output except `generated_utc` and `git_sha`. LLM outputs cannot be regenerated exactly; `verify` covers the simulation and scoring of every logged scheme, not the proposals.
