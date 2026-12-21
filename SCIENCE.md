# Science, validation and limitations

Breakline runs a real 2D flood model, not a lookup table or a learned surrogate. This page describes the method, what it reproduces, what it does not, and how to rerun the checks. Every number below is from one of the committed result files (`bench/results/validation_bewdley.json`, `bench/results/validation_ironbridge.json`, `bench/results/hydraulic_checks.json`, `bench/results/defence_checks.json`, `bench/results/lisflood_parity.json`) or from the two showcase session logs named below. `uv run breakline bench report` rebuilds `bench/results/summary.json` and `bench/results/REPORT.md` from those committed files. The project is a **screening tool**: it is not for engineering design, planning consent or certification.

## Method

- **Solver.** Local inertial shallow-water equations (Bates et al. 2010) with the de Almeida et al. (2012) q-centred flux weighting, Manning friction and an upwind-sign guard. The kernel is C++ and is called from Python; schemes are simulated in parallel across threads.
- **Grid.** 8 m square cells. Bewdley is a 160 × 176 cell domain (1.80 km²) on an 8 m grid. Buildings are not obstacles in the solver; defences are raised terrain cells.
- **Inputs.** Terrain is the Environment Agency 1 m LiDAR composite DTM resampled to 8 m. The channel bed is lowered 1.6 m below the LiDAR water surface, Manning's n is a uniform 0.035, inflow comes from the EA gauge hydrograph, and the downstream boundary holds the gauge stage minus a fitted water-surface slope. Each site's assumptions are recorded in its site pack (see `DATA.md`).
- **Time step and windows.** Bewdley runs at dt = 0.45 s. A **screen** window is 6 hours ending 1 hour after the peak (12 frames); a **full** window runs from 36 hours before the peak to 12 hours after it (48 frames). Running maxima, peak outflow and downstream stage cover only steps after a 1 hour warm-up, which removes the cold-start transient; frames, outflow and mass balance cover the whole window.
- **Schemes.** A scheme is a set of defence elements: bank walls, embankments or demountable barriers, freehand polylines, or the existing EA defence lines raised by 0.0–0.5 m. The compiler rasterises each element at its crest, removes channel cells, rejects elements that cross the river, too many building cells or exceed the height limits, and adds tie-ins to high ground. Diagnostics are warnings or critical failures.
- **Impacts, cost and score.** A building floods when water reaches its walls (depth ≥ 0.10 m at any of its cells) and the water surface at it exceeds its floor level, taken as ground plus 0.20 m. Properties are the UPRN points inside flooded buildings. Flooded depth is mapped to damage with the JRC European residential depth–damage curve; cost uses EA unit-cost reports. The score rewards properties protected and penalises newly flooded properties, cost and downstream rise, with brief rules as hard constraints.

## Validation against recorded floods

`breakline validate <site>` simulates the event with no scheme and compares the maximum wet extent (depth ≥ 0.10 m) with the EA recorded flood outline, excluding channel cells. CSI is the intersection-over-union of wet and recorded cells; hit rate, false-alarm ratio and bias decompose it. The **plane** column is a sloping-plane baseline fitted to the gauge level with no flow model: it wets cells where a flat water surface exceeds the ground.

| Site | Event | Window | CSI | Hit rate | FAR | Bias | Gauge peak error (m) | Mass error (%) | Plane CSI |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| bewdley | nov2000 | full | 0.8260 | 0.9834 | 0.1623 | 1.1739 | 0.4480 | 0.0002 | 0.8529 |
| bewdley | nov2000 | screen | 0.8260 | 0.9834 | 0.1623 | 1.1739 | 0.4479 | 0.0249 | 0.8529 |
| bewdley | oct1998 | full | 0.6314 | 0.7820 | 0.2337 | 1.0206 | 0.6115 | 0.0001 | 0.6067 |
| bewdley | oct1998 | screen | 0.6314 | 0.7820 | 0.2337 | 1.0206 | 0.6115 | 0.0095 | 0.6067 |
| ironbridge | nov2000 | full | 0.5165 | 0.9165 | 0.4580 | 1.6908 | n/a | 0.0001 | 0.5782 |
| ironbridge | nov2000 | screen | 0.5165 | 0.9165 | 0.4580 | 1.6908 | n/a | 0.0158 | 0.5782 |

The November 2000 Bewdley event passes the CSI ≥ 0.60 rule (0.8260). The model overestimates the gauge peak by about 0.45 m in 2000 and 0.61 m in 1998. Overlay images are in `web/public/evidence/`.

**Honest framing.** The flat sloping plane scores slightly **higher** than the dynamic model on November 2000 (CSI 0.8529 against 0.8260). The outline match therefore shows that the terrain and water levels are about right; on its own it does **not** show that the flow dynamics are skilful. What a plane cannot do is represent defences: it cannot block a flow path, hold water back, or push water onto other properties. That is what the hydraulic checks and the scheme runs test, and it is why the dynamic model is still needed.

Ironbridge, the second site, has a CSI of 0.5165, below the 0.60 threshold. It is shown as **unvalidated** in the app. Its simulation over-predicts the recorded outline at the town, and its gauge datum comes from the EA flood-monitoring station because the hydrology API does not carry one. No calibration is fitted for the second site.

## Hydraulic evidence beyond the outline

**Existing defences change the outcome as recorded.** Running the EA's Severnside defences (`uv run breakline baseline ea --brief bench/briefs/B1.json --before 2010`) on November 2000 tests whether walls block flow the way the record says they did. The EA's published figure is about 174 properties protected by the Severnside scheme; agreement within a factor of 2 (87–348) is treated as consistent.

| Check | Event | Value | Reference | Note |
|---|---|---:|---:|---|
| EA defences before 2010, registered crest, screen | nov2000 | 0 | 174 | Registered crest 22.30 m overtopped by 0.51 m; Severnside N+S protected 0 of 81; newly flooded 48 (27 in Load Street); not consistent |
| EA defences before 2010, crest override, screen | nov2000 | 81 | 174 | Assumption: demountable panels on the 22.30 m wall raise the crest to 23.30 m; Severnside N+S protected 81 of 81; newly flooded 21; Severnside fully dry from 22.78 m (0.52 m margin); 81/174 = 0.47, just outside the factor-2 band (87–348) because the 8 m areas undercount |
| All 17 EA assets, crest override, screen | nov2000 | 107 | 174 | Severnside N+S protected 81 of 81; newly flooded 22 |
| EA defences before 2010, registered crest, full | nov2000 | 0 | 174 | As screen: overtopped by 0.51 m; protected 0 of 81; newly flooded 48 |
| EA defences before 2010, crest override, full | nov2000 | 81 | 174 | As screen: protected 81 of 81; newly flooded 21 |
| All 17 EA assets, crest override, full | nov2000 | 107 | 174 | Severnside N+S protected 81 of 81; newly flooded 22 |
| Model gauge peak error | nov2000 | 0.448 | 0.0 | Model gauge peak is +0.45 m high; the registered 22.30 m crest is the fixed wall the demountable panels stand on, about equal to the recorded level there, and is overtopped even at the best calibration (+0.27 m) |

Two things to read from this table. First, the 22.30 m figure is the fixed wall the demountable panels stand on, about equal to the recorded flood level there (the gauge peak less the fitted water-surface slope). The panels deploy to 23.30 m, the level carried by the neighbouring demountable asset 77860, and that is the crest the override uses. The registered 22.30 m wall is overtopped by 0.51 m and protects nobody, and it stays overtopped even at the deepest, roughest calibration (n = 0.020, bed +3.0 m: +0.27 m; `bench/results/defence_checks.json`). Second, the 23.30 m crest is an **assumption** (panels deployed), not a separate EA record; with it the model protects 81 of the 81 Severnside properties in the pack and newly floods 21 elsewhere. That is 0.47× the EA's figure, just outside the factor-2 band, mainly because the 8 m property areas undercount homes. A plane model cannot produce either result, because it has no walls and no redistribution of water.

**What "newly flooded 21" means.** The deployed-panel wall narrows the wet cross-section along its reach by about 10% (median over the wall's rows), and the river level rises 0.11–0.19 m behind it. Of the 21 newly flooded properties, 18 are one building (460) across the river that lies wholly inside the recorded November 2000 outline (14 of 14 cells) and that the baseline misses by 4 mm; the other three are single properties outside the outline, each within 4 cm of the threshold. A further 48 properties sit within 5 cm of the flooding threshold in the baseline, so property counts near the threshold are indicative: any scheme that raises the river at all flips them (`bench/results/defence_checks.json`).

**February 2020: the defences behave as recorded.** With the pre-2010 EA defences at the pack crests, the model keeps Severnside North and South dry (0 of 81 properties) and floods Beales Corner (26 of 34), matching what happened in February 2020, when the Severnside barriers held and Beales Corner flooded. Without defences, 163 properties flood, including all 58 in Severnside North and all 23 in Severnside South. A flat plane fitted to the gauge floods Severnside North (58 of 58) and keeps Severnside South dry (0 of 23), so it fails the check on Severnside North: it cannot block a flow path. The site pack has no recorded 2020 flood outline, so this is a pattern match by area, not a scored extent (`bench/results/defence_checks.json`, produced by `uv run breakline baseline ea --brief bench/briefs/B3.json --before 2010`).

**Agreement with LISFLOOD-FP.** Sixteen compiled schemes on November 2000 were re-run in LISFLOOD-FP 8.1.0 (double precision). Wet-extent IoU is 0.9989–1.0000 (median 0.9995, target ≥ 0.99) and mean depth difference is 1.9 mm (range 0.6–2.7 mm). Both models' maxima cover the hour after the 1 hour warm-up (`bench/results/lisflood_parity.json`). This is a check of the solver against an established code on identical inputs, not against observations.

**Physics tests.** The test suite includes a lake at rest, closed-box mass conservation, rotation symmetry (rotating the domain and inflow edge), wall blocking, and an 8-connected diagonal wall with no leak. The kernel also has a parity test against a reference implementation on identical Bewdley inputs.

**What the AI actually found.** In the two showcase sessions (November 2000, £15m budget, three priority areas, no newly flooded properties allowed), Ultra-fast simulated 46 proposals; one met the brief, and it protects **0** properties. Standard simulated 51 proposals; none met the brief. The sources are the session logs `40173eee9c7949c19112828ee19f51ec` (Ultra-fast) and `20bfd24361184d9489a510dbcd681bf0` (Standard). The tool's value in these runs is not that the AI found a protective scheme. It is that the physics check catches proposals that look good on the score but fail the brief: the highest-scoring failed idea, the four existing EA lines at their as-built crests, keeps 107 properties dry, but it newly floods 22 others and costs £19.6m against the £15m budget. The app's "Your turn" sandbox shows the same trade-off live: putting up both Severnside lines (any raise from 0 to 0.5 m gives the same result) protects 81 properties but newly floods 21 others, so it fails the brief. Neither escalation nor the memo was exercised in these sessions: the Ultra-fast session scheduled two escalations to Claude in round 3, and both calls failed because `ANTHROPIC_API_KEY` was not set; both sessions ended with `memo: null`.

## Robustness

`breakline robust` is the uncertainty statement for a session's ranking. It takes the session's top `k` feasible screen runs plus the do-nothing baseline and re-runs them under 27 perturbations: Manning's n ∈ {0.030, 0.035, 0.040} × channel bed offset ∈ {−0.4, 0, +0.4} m × inflow scale ∈ {0.9, 1.0, 1.1}. It reports, per scheme, the minimum, median and maximum properties protected; the share of perturbations in which the top scheme stays first; and the median Kendall τ against the nominal ranking. There is no pass threshold; it states how much the ranking depends on parameters nobody knows exactly.

## Reproducing these results

```bash
# Validation against recorded outlines (full window by default; add --window screen)
uv run breakline validate bewdley
uv run breakline validate ironbridge
# writes bench/results/validation_<site>.json and web/public/evidence/validation_<site>_<event>.png

# Robustness of a session's top 4 schemes under 27 perturbations
uv run breakline robust var/sessions/<session-id> --top 4
# writes bench/results/robust_<session-id>.json

# Re-simulate every logged run in a session or replay and compare with its recorded metrics
uv run breakline verify <session-directory>

# Pre-2010 EA defences on February 2020 (defended-event check)
# writes a session directory under var/sessions; bench/results/defence_checks.json records its property counts by area
uv run breakline baseline ea --brief bench/briefs/B3.json --before 2010

# Reproduce the values in bench/results/defence_checks.json
uv run python scripts/checks/e5_feb2020.py  # Feb 2020 defended check
uv run python scripts/checks/e2c_ea.py      # registered crest under calibrated parameters
uv run python scripts/checks/e3_newly.py    # newly flooded buildings, cross-section and rise

# Engine speed benchmark
uv run breakline sim bench bewdley --n 16 --window screen --reps 5

# Rebuild bench/results/summary.json and bench/results/REPORT.md from committed results
uv run breakline bench report
```

`verify` recompiles and re-simulates every recorded run and compares property counts, flooded buildings, metrics and max-depth extents with tolerances for cross-build floating-point noise; it exits non-zero on any mismatch.

## Limitations

- **8 m cells.** Walls are 8 m wide in the model, and buildings are not represented as obstacles.
- **Uniform roughness; no bridges, culverts or drainage.** Manning's n is 0.035 everywhere.
- **The channel bed is guessed.** It is lowered 1.6 m below the LiDAR water surface; there is no surveyed bathymetry.
- **The LiDAR is newer than the floods.** Permanent defences built since may appear in the terrain surface.
- **Gauge peak overestimated by about 0.5 m** (0.45 m in 2000, 0.61 m in 1998). CSI alone is weak evidence because the sloping-plane baseline scores higher on November 2000.
- **Single-reach domains with one inflow.** Tributaries are ignored.
- **Buildings come from generalised OS OpenMap Local footprints**, which can merge terraces. Properties are UPRN points, which include some non-dwellings, so property counts should be treated as an upper bound.
- **Floor level is assumed to be 0.20 m above ground** (EA NaFRA 2024: floors are "often by around 20 cm" above surrounding land); there are no surveyed thresholds. The same threshold defines the flooded rule.
- **The bank lines come from the LiDAR water surface**, not from surveyed bank tops.
- **Climate uplift** scales the whole hydrograph by the peak-flow allowance and shifts the stage through the fitted rating curve.
- **The cost is a screening estimate (±50%)**, calibrated on three Bewdley schemes. It excludes land, utilities, pumping, maintenance and optimism bias.
- **Damages come from one event**, use a European residential curve for every building and are not annualised. The ratio shown is not an appraisal benefit–cost ratio.
- **The downstream rise is inferred** from peak outflow through the rating curve, not modelled downstream.
- **The second site (Ironbridge) is unvalidated** (CSI 0.5165, below 0.60) and is labelled as such in the app.
- **Showcase defence boundary assumption.** The Beales Corner South defence line extends past the southern edge of the model grid. The model assumes it ties in beyond the boundary; protection that relies on that line depends on this unverified assumption, and the compiler emits an `outside_domain` warning.
- **The registered crest of one Bewdley wall (asset 164677) is overtopped in the model.** The 22.30 m registered figure is the fixed wall the demountable panels stand on, about equal to the recorded flood level there; the deployed panels reach 23.30 m, the level carried by the neighbouring demountable asset 77860. The hydraulic checks above use that 23.30 m crest (panels deployed); it is not a separate EA record, and the registered 22.30 m wall is overtopped by 0.51 m and stays overtopped even at the best calibration (+0.27 m).
- **Newly flooded property counts are indicative.** The 21 newly flooded properties under the 23.30 m crest include one 18-property building (460) that lies wholly inside the recorded November 2000 outline and that the baseline misses by 4 mm; 48 properties sit within 5 cm of the flooding threshold.
- **The AI results are limited.** In the showcase sessions the AI's only feasible scheme protects 0 properties and the Standard model found no feasible scheme. Neither Claude escalation nor the Nexus memo was exercised: both escalation calls failed because `ANTHROPIC_API_KEY` was not set, and both sessions ended with `memo: null`. Breakline is a fast physics check on proposals, not evidence that an AI can design a protective scheme at Bewdley.
- **A screening tool, not for design or certification.** It is for comparing options early, in seconds, before any engineering study.
