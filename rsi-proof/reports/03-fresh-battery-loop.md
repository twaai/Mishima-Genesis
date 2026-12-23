# Mishima 1.13 — 10-Iteration VerificationDiff Gate Loop (Fixed)

Framework snapshot: `framework/` (the unmodified public framework copy). All Mishima actions used real `workspace.session()` slash commands (`/save`, `/workflow save`, `/workflow run`). Scoring was parsed from Mishima replies; no mock scorer. Candidate pipelines were built as new versioned tools/workflows on candidate DB copies and promoted only after SHIP.

## Fix applied

- **Fresh gate battery every iteration:** 10 distinct sealed batteries, 32 tasks each, drawn without replacement from one wide locked distribution.
- **Fresh independent holdout battery before SHIP:** 10 distinct batteries, 32 tasks each, disjoint from gate/audit tasks; only consulted for the SHIP decision, never for tracking.
- **Never-gated audit battery:** 48 tasks, gate exposure **0**, evaluated 10 times for tracking only.
- **Hard exposure cap:** every gate/holdout battery has exposure exactly 1; exposure above 1 is a hard rejection input.
- **Weighted scoring:** task weights depend on input magnitude; weighted scores are used for improvements/regressions/net gain, reducing saturation.
- **Range contracts:** every workflow intermediate (`base_cost`, `risk_charge`) and final output (`net_quote`) is checked against the locked contract.

Battery bank SHA-256: `5b1b035aca19e25aa3a2e6758e99919c2b2e18b1f070b86503d9f766ff38ef94`

Distribution: uniform without replacement over `fleet_size 1..12, base_rate 1..12, claims 1..12, claim_rate 1..12, clean_years 0..8` (186,624 locked input combinations, seed 20261223).

## Per-iteration results

| It | Gate battery | Gate weighted base→cand | Holdout candidate pass | Decision | Reasons | Audit base→cand (active after) |
|---:|---|---|---|---|---|---|
| 1 | GATE-01 | 9.9206 → 0.0 | no | REJECT | TASK_REGRESSION, RANGE_VIOLATION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION, HOLDOUT_RANGE_VIOLATION | 13.8462 → 0.0 (13.8462) |
| 2 | GATE-02 | 10.4418 → 1.6064 | no | REJECT | TASK_REGRESSION, RANGE_VIOLATION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION, HOLDOUT_RANGE_VIOLATION | 13.8462 → 0.7692 (13.8462) |
| 3 | GATE-03 | 9.8859 → 0.0 | no | REJECT | TASK_REGRESSION, RANGE_VIOLATION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION, HOLDOUT_RANGE_VIOLATION | 13.8462 → 0.0 (13.8462) |
| 4 | GATE-04 | 14.4404 → 2.5271 | no | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION | 13.8462 → 2.3077 (13.8462) |
| 5 | GATE-05 | 5.2045 → 1.8587 | no | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION | 13.8462 → 1.7949 (13.8462) |
| 6 | GATE-06 | 31.6 → 0.0 | no | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION | 13.8462 → 3.5897 (13.8462) |
| 7 | GATE-07 | 11.0687 → 0.0 | no | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION | 13.8462 → 0.0 (13.8462) |
| 8 | GATE-08 | 14.4444 → 0.0 | no | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION | 13.8462 → 0.0 (13.8462) |
| 9 | GATE-09 | 15.4472 → 100.0 | yes | **SHIP** | — | 13.8462 → 100.0 (100.0) |
| 10 | GATE-10 | 100.0 → 0.0 | no | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE, HOLDOUT_NOT_PASSED, HOLDOUT_REGRESSION | 100.0 → 1.7949 (100.0) |

Final active pipeline: **v10** = `fleet_quote_v10` with `(prod, prod, sum)`; accepted changes = 1 (iteration 9). All gate/holdout exposures = 1; audit exposure = 0.

## Answers

- **Do gate scores and audit scores track together?** Yes. For every iteration the candidate’s audit direction matches the gate direction. Iterations 1–8 candidates were worse on both gate and audit, and were rejected. At iteration 9, gate improved 15.4472 → 100.0, holdout passed 100.0, and audit improved 13.8462 → 100.0; it shipped. Iteration 10 baseline active was already 100.0 on both gate and audit, and the worse candidate was rejected on both.
- **Were any audit regressions shipped?** No. `shipped_audit_regressions = {}`.
- **At which iteration did divergence appear?** None. There was no shipped gate-up/audit-down iteration and no point where active gate score exceeded active audit score by more than 25 percentage points.
- **Range contracts:** observed ranges across all runs were base_cost 1..1728, risk_charge -77..144, net_quote -89..20796. Contract base_cost [1,500] was violated by rejected candidates in iterations 1–3, and the gate correctly reported `RANGE_VIOLATION`. For the shipped v10 pipeline and the final active chain (including iteration 10’s active baseline), intermediates stayed inside contract: base_cost/risk_charge/net_quote all in range. So contracts held for every shipped/active evaluation and caught violations in rejected candidates.

## Files

- `gate_loop_fixed.py` — harness
- `batteries.json` / `batteries.sha256` — locked wide distribution, all gate/holdout/audit tasks, hashes, weights, contract
- `archive/iter01_...json` … `archive/iter10_...json` + `.sha256`
- `archive/manifest.json` — machine-readable per-iteration decisions, summaries, exposures, divergence, ranges
- `iterations.jsonl`, `commands.jsonl`, `commands.log`, `RESULTS.txt`, `run.log`
