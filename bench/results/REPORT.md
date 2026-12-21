# Breakline benchmark report

- generated_utc: 2026-12-21T01:36:08.577046Z
- git_sha: 520d684819d89080e6d7322739cadafd4f2ae94d

## Claims

| Claim | Holds | Numbers |
| --- | --- | --- |
| C1 | yes | bewdley nov2000 full CSI 0.8260 (threshold 0.60) |
| C2 | no | best 16x screen median 3.342 s on nixos (AMD Ryzen AI 9 HX PRO 370 w/ Radeon 890M, 24 cores); target <= 3.0 s |
| C3 | pending | B1 vs random: pending (best@128 none vs none, verified_best none vs none, wins 0/0); B1 vs nsga: pending (best@128 none vs none, verified_best none vs none, wins 0/0); B2 vs random: pending (best@128 none vs none, verified_best none vs none, wins 0/0); B2 vs nsga: pending (best@128 none vs none, verified_best none vs none, wins 0/0); B3 vs random: pending (best@128 none vs none, verified_best none vs none, wins 0/0); B3 vs nsga: pending (best@128 none vs none, verified_best none vs none, wins 0/0); C3 pending |
| C4 | pending | target none; standard: pending; frontier: pending; pending |
| C5 | yes | 4 verification reports, 0 mismatches |
| C6 | pending | pending |
| C7 | not measured | not measured |

## Validation

| Site | Event | Window | CSI | Hit rate | FAR | Bias | Gauge peak error (m) | Mass error (%) | Plane CSI | Image |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| bewdley | nov2000 | full | 0.8260 | 0.9834 | 0.1623 | 1.1739 | 0.4480 | 0.0002 | 0.8529 | evidence/validation_bewdley_nov2000.png |
| bewdley | nov2000 | screen | 0.8260 | 0.9834 | 0.1623 | 1.1739 | 0.4479 | 0.0249 | 0.8529 | evidence/validation_bewdley_nov2000.png |
| bewdley | oct1998 | full | 0.6314 | 0.7820 | 0.2337 | 1.0206 | 0.6115 | 0.0001 | 0.6067 | evidence/validation_bewdley_oct1998.png |
| bewdley | oct1998 | screen | 0.6314 | 0.7820 | 0.2337 | 1.0206 | 0.6115 | 0.0095 | 0.6067 | evidence/validation_bewdley_oct1998.png |
| ironbridge | nov2000 | full | 0.5165 | 0.9165 | 0.4580 | 1.6908 | none | 0.0001 | 0.5782 | evidence/validation_ironbridge_nov2000.png |
| ironbridge | nov2000 | screen | 0.5165 | 0.9165 | 0.4580 | 1.6908 | none | 0.0158 | 0.5782 | evidence/validation_ironbridge_nov2000.png |

## Engine speed

| Site | Host | CPU | Cores | n | Window | Median (s) | p95 (s) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| bewdley | 192.168.1.9 | Apple M1 Pro | 8 | 16 | screen | 10.433 | 11.019 |
| bewdley | Bhandari | Intel(R) Core(TM) Ultra 9 285H | 16 | 16 | screen | 6.685 | 7.409 |
| bewdley | Dhruvs-MacBook-Air.local | Apple M1 | 8 | 16 | screen | 15.611 | 17.082 |
| bewdley | nixos | AMD Ryzen AI 9 HX PRO 370 w/ Radeon 890M | 24 | 16 | screen | 3.342 | 3.367 |

## AI contribution (C3)

pending

C3 rule: ultrafast beats an arm on a brief when its median `best@128` over 3 seeds is greater, it wins at least 2 of the 3 same-seed pairs, and its median `verified_best` (full window) is also greater. A screening win that does not hold on the full window is reported as "screening only" and does not count.

| Brief | Opponent | ultrafast best@128 median | opponent best@128 median | wins | ultrafast verified_best median | opponent verified_best median | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | random | none | none | 0/0 | none | none | pending |
| B1 | nsga | none | none | 0/0 | none | none | pending |
| B2 | random | none | none | 0/0 | none | none | pending |
| B2 | nsga | none | none | 0/0 | none | none | pending |
| B3 | random | none | none | 0/0 | none | none | pending |
| B3 | nsga | none | none | 0/0 | none | none | pending |
| B1 | oneshot | none | none | 0/0 | none | none | pending |
| B2 | oneshot | none | none | 0/0 | none | none | pending |
| B3 | oneshot | none | none | 0/0 | none | none | pending |

C3: **pending**

Effect of feedback (`oneshot` against `ultrafast`):
- B1: ultrafast pending oneshot (best@128 none vs none; verified_best none vs none; wins 0/0)
- B2: ultrafast pending oneshot (best@128 none vs none; verified_best none vs none; wins 0/0)
- B3: ultrafast pending oneshot (best@128 none vs none; verified_best none vs none; wins 0/0)

No p-values are reported: 3 seeds is small. If C3 fails, the sample-efficiency view below (`best@32`, `best@64`, repair rate) is the fallback evidence and the pitch changes to "explainable, fast to a good answer".


### Original B2 — historical comparison

The original November 2000 scenario with 30% uplift gave no protection in the team's preliminary checks. The table preserves the seed 0 results recorded in the earlier run log before the change. The original raw sessions were unavailable in this checkout. These figures are excluded from C3 and C4.

| Arm | Feasible | Best screen score | Best full-window score |
|---|---:|---:|---:|
| Random | 72 | -0.0754 | -0.0613 |
| NSGA-II | 118 | -0.0637 | -0.0637 |

The replacement uses October 1998 with the same 30% uplift, £20m budget, four priority areas and safety limits. The observer used a fixed candidate order and selected the first distinct event/uplift pair with priority flooding in the full-window do-nothing run and at least one feasible verified scheme protecting a priority property across the two non-AI arms. This selection favours scenarios where a baseline can find protection. The selection runs do not count as formal benchmark evidence.

## Speed (C4)

pending

Target: `best - 0.1 * abs(best)` using the highest feasible B1 `best@128`. C4 rule: `speedup(X) = median time_to_target(X) / median time_to_target(ultrafast)`; a censored median is +inf and is reported as a lower bound using the session length. C4 holds when speedup(standard) >= 2 and speedup(frontier) >= 3.

C4: **pending**

LLM microbenchmark:

pending

## Robustness

pending

## Verification

| Session | Runs | Mismatches | OK |
| --- | --- | --- | --- |
| 20bfd24361184d9489a510dbcd681bf0 | 130 | 0 | yes |
| 40173eee9c7949c19112828ee19f51ec | 122 | 0 | yes |
| bewdley-random-20261219T065245-6d4d | 134 | 0 | yes |
| e21ce98c96c34dc18129135f473a628b | 134 | 0 | yes |

## Cost

Cost calibration: computed £20,100,000 vs reference £29,000,000 (factor 6.0, within True)

LLM cost by arm: pending

## Hydraulic checks

| Check | Event | Value | Reference | Note |
| --- | --- | --- | --- | --- |
| ea_before_2010_protected_registered_screen | nov2000 | 0 | 174 | screen window; asset 164677 registered crest 22.30 m overtopped by 0.51 m; Severnside N+S protected 0 of 81; newly flooded 48 (27 in Load Street); 0/174 protected, not consistent |
| ea_before_2010_protected_override_screen | nov2000 | 81 | 174 | screen window; assumption: demountable panels on asset 164677 wall raise crest 22.30 to 23.30 m; Severnside N+S protected 81 of 81; newly flooded 21; Severnside fully dry from 22.78 m (0.52 m margin); 81/174 = 0.47, just outside the factor-2 band (87-348) because the 8 m areas undercount |
| ea_all_assets_protected_override_screen | nov2000 | 107 | 174 | screen window; all 17 EA assets with asset 164677 crest override 23.30 m; Severnside N+S protected 81 of 81; newly flooded 22 |
| ea_before_2010_protected_registered_full | nov2000 | 0 | 174 | full window; asset 164677 registered crest 22.30 m overtopped by 0.51 m; Severnside N+S protected 0 of 81; newly flooded 48 (27 in Load Street); 0/174 protected, not consistent |
| ea_before_2010_protected_override_full | nov2000 | 81 | 174 | full window; assumption: demountable panels on asset 164677 wall raise crest 22.30 to 23.30 m; Severnside N+S protected 81 of 81; newly flooded 21; Severnside fully dry from 22.78 m (0.52 m margin); 81/174 = 0.47, just outside the factor-2 band (87-348) because the 8 m areas undercount |
| ea_all_assets_protected_override_full | nov2000 | 107 | 174 | full window; all 17 EA assets with asset 164677 crest override 23.30 m; Severnside N+S protected 81 of 81; newly flooded 22 |
| model_gauge_peak_error_nov2000 | nov2000 | 0.448 | 0.0 | model gauge peak is +0.45 m high on nov2000; the 22.30 m registered crest is the fixed wall the demountable panels stand on and stays overtopped by 0.27 m even when calibration cuts the gauge error to +0.07 m, so the gauge overestimate is not the cause (inference) |

## User value (C7)

The team cancelled the trial because no participants were available. The trial had 0 participants. No time or quality comparison was made.

C7: **not measured**

## Reproducibility

Generated by `uv run breakline bench report` from committed files. Running it twice on the same committed files gives identical output except `generated_utc` and `git_sha`. LLM outputs cannot be regenerated exactly; `verify` covers the simulation and scoring of every logged scheme, not the proposals.
