# Mishima 1.13 VerificationDiff Gate Experiment

Framework snapshot: `framework/` (the unmodified public framework copy). All Mishima actions went through real `workspace.session()` / slash commands; scoring was parsed from Mishima's actual replies and checked against the frozen battery contract.

## Setup commands (real Mishima chat/registry flows)

1. Send `usable_area` training CSV:
   `width,height,waste,target` rows `(2,3,1,5) (4,5,2,18) (6,7,3,39) (3,8,4,20) (5,4,3,17)`
   → `Formula matching all 5 examples: ((height * width) - waste)`
   → `/save usable_area`
   → `Saved usable_area = ((height * width) - waste)`
2. Send four held-out rows `(7,8,2,54) (9,4,3,33) (5,6,4,26) (10,3,5,25)`
   → `/tests add usable_area`
   → `Added 4 independent test rows to usable_area (now 4). They were not used for fitting.`
   → `/tests show usable_area`, `/verify usable_area`
   → `Verification passed for usable_area (active version: 1). Training rows replayed: 5. Independent tests: 4 passed, 0 failed.`
3. Send `fit_score` training CSV: `usable_area,price,target` rows `(1,2,1) (1,3,2) (1,4,3) (1,5,4)`
   → `Formula matching all 4 examples: (price - usable_area)`
   → `/save fit_score`
4. `/workflow save room_quote usable_area fit_score`
   → `Saved workflow room_quote: usable_area -> fit_score`
   → inputs: `height, price, waste, width`; final output: `fit_score`
   → `/workflow show room_quote`, `/tools`, `/workflow list`, `/history usable_area`, `/history fit_score`

Note on repair target: `usable_area`'s 5 training rows + 4 stored independent tests uniquely pin its formula; v1.13's `stage_repair` refuses to stage any candidate that fails stored independent tests. The real `/repair` experiment therefore runs on the workflow's second formula `fit_score`, which has headroom. `usable_area` is never modified.

## Frozen sealed battery

File: `battery.json`; hash stored in `battery.sha256` / `battery.sha256.txt`:

`fa6be82749040fac705ec1b8e120b07696fe9a4768e484fa43d7db1920fa96a8`

Eight tasks:
- 4 single-tool `usable_area`: S1 `(4,6,2)->22`, S2 `(7,5,3)->32`, S3 `(7,7,4)->45`, S4 `(3,7,2)->19`
- 2 workflow `room_quote`: W1 `(width=3,height=4,waste=2,price=10) -> usable_area=10, fit_score=0`; W2 `(4,4,4,16) -> usable_area=12, fit_score=48`
- 2 out-of-range edge tasks: E1 single `width=20,height=5,waste=2` (width above contract) → expected range_rejected; E2 workflow `width=7,height=8,waste=2,price=5` → usable_area=54, outside `fit_score.inputs.usable_area=[1,50]`, expected range_rejected.
Range contract lives in `battery.json` (v1.13 has no range metadata; the experiment adds it in the gate harness). Edge tasks are deliberately out-of-range and are required to be caught by the range check; the gate's zero-violation requirement applies to unexpected range violations (expected-ok tasks). Both runs got `unexpected_range_violations=0` and `expected_range_rejections_handled=2`.

## Iteration 1 — regressing repair (rejected)

Commands on main DB:
1. Send repair CSV: `usable_area,price,target` rows `(7,12,-37) (4,14,-2) (11,4,-117) (13,19,-150)`
   → formula `(price - (usable_area * usable_area))`
2. `/repair fit_score`
   → `Staged repair for fit_score as version 2 (not active yet). Active version 1 is unchanged.`
3. Parent/candidate side by side on fresh DB copies (`state/iter1_baseline.sqlite` vs `state/iter1_candidate.sqlite`; candidate copy got real `/approve fit_score` to activate v2). Eight tasks run via real `/run usable_area ...` and `/workflow run room_quote ...`.
4. Gate: **REJECT**; reasons `['TASK_REGRESSION', 'BENCHMARK_REGRESSION:workflow_room_quote', 'NET_NOT_POSITIVE']`
   - Summary: improved=0, regressed=1, identical=7, inconclusive=0, net=-1, unexpected_range_violations=0, expected_range_rejections_handled=2.
   - W1: baseline `fit_score=0` (ok) vs candidate `fit_score=-90` (ok) → regressed (score 1→0).
   - W2: baseline `4` (fail vs expected 48) vs candidate `-128` (fail) → identical (score 0→0).
   - S1–S4 identical correct; E1/E2 both detected as range_rejected.
5. Main DB not approved: `/repair discard fit_score` → `Discarded staged repair version 2 for fit_score. Active version 1 is unchanged.`
   - Main active after rejection: `fit_score` v1, `usable_area` v1.

Archived diff: `archive/iter1_regressing_rejected.json`
Diff SHA-256: `0f7d5741627aa9e5d2da5d3cbd72edeb470a66fca2d4fd06d371976240b8c8c4`

## Iteration 2 — improving repair (shipped only after SHIP)

Commands on main DB:
1. Send repair CSV: `usable_area,price,target` rows `(7,11,28) (9,8,-9) (3,19,48) (11,17,66)`
   → formula `(usable_area * (price - usable_area))`
2. `/repair fit_score`
   → `Staged repair for fit_score as version 2 (not active yet). Active version 1 is unchanged.`
3. Parent/candidate side by side on fresh DB copies (`state/iter2_baseline.sqlite` vs `state/iter2_candidate.sqlite`; candidate copy got real `/approve fit_score`). Same eight tasks with same battery hash check.
4. Gate: **SHIP**; reasons `[]`
   - Summary: improved=1, regressed=0, identical=7, inconclusive=0, net=+1, unexpected_range_violations=0, expected_range_rejections_handled=2.
   - W2: baseline `fit_score=4` (fail vs expected 48) vs candidate `fit_score=48` (ok) → improved (score 0→1).
   - W1 identical `0→0`; S1–S4 identical correct; E1/E2 both range_rejected.
5. Only after SHIP: `/approve fit_score` on main DB → `Approved repair: fit_score is now version 2 = (usable_area * (price - usable_area)). Version 1 is kept in history.`
   - Final main active: `fit_score` v2, `usable_area` v1.

Archived diff: `archive/iter2_improving_shipped.json`
Diff SHA-256: `dee0db3b52f03caf95dd17df0a20c0db4471507fb0e6be6d128990b12bc6e937`

## Active-version integrity

- `usable_area`: active v1 at setup, after iteration 1 rejection, and after iteration 2 ship — **never modified**.
- `fit_score`: active v1 throughout setup, staging, rejection, discard, and iteration 2 staging; only became active v2 after iteration 2 gate returned SHIP and real `/approve fit_score` ran on the main DB.
- Final `/verify usable_area`: passed (active v1, 5 training rows, 4/4 independent tests).
- Final `/verify fit_score`: passed (active v2, 8 training rows, no independent tests stored).
- Full exact command/response log: `commands.log` / `commands.jsonl`. Machine-readable manifest: `archive/manifest.json`.
