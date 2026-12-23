# Mishima 1.13 — Autonomous Gate Loop on Generated Harder Tasks

Framework snapshot: `framework/` (the unmodified public framework copy). All Mishima actions used real `workspace.session()` slash commands (`/save`, `/workflow save`, `/workflow run`). No human repair step. The autonomous proposer inspects the last rejected iteration's per-task deltas and range violations, picks the weakest chain formula, generates a repair CSV, and saves it with real `/save` syntax. Candidate changes are new versioned tools/workflows and are deployed only after SHIP.

Generated stream SHA-256: `30b30228c26a87550606f017301819aee9501f9f8578b42a199200a6bdf5ef82`

## Difficulty generator

- **Wider input ranges:** `fleet_size 1..40`, `base_rate 1..40`, `claims 1..40`, `claim_rate 1..40`, `clean_years 0..30` (original static batteries used `1..12` and `0..8`).
- **Deeper formula targets:** each iteration replaces 1 or 2 chain stages with a different pool formula, including nested two-operation formulas.
- **Active fails by construction:** every generated task is filtered so the current active pipeline does not produce the sealed expected output.
- **Sealed per-task contract:** each task carries its own expected output, expected intermediate stages, and exact per-stage range contract.
- **Fresh batteries:** 10 fresh gate batteries (32 tasks) and 10 fresh independent holdout batteries (32 tasks), exposure cap 1, never reused.
- **Audit battery:** the original 48-task chain battery, gate exposure 0, tracking only.

## Per-iteration results

| It | Proposal source | Weakest | Proposed formula | Gate weighted base→cand | Holdout pass | Decision | Audit base→cand (active after) |
|---:|---|---|---|---|---|---|---|
| 1 | DIAG-00 | risk_charge | cr*(cl+cy) | 0.0 → 0.0 | no | REJECT | 13.8462 → 8.7179 (13.8462) |
| 2 | iter01 | net_quote | rc+bc*rc | 0.0 → 100.0 | yes | **SHIP** | 13.8462 → 1.7949 (1.7949) |
| 3 | iter01 | net_quote | rc+bc*rc | 0.0 → 0.0 | no | REJECT | 1.7949 → 1.7949 (1.7949) |
| 4 | iter03 | base_cost | fs*(fs+br) | 0.0 → 0.0 | no | REJECT | 1.7949 → 0.0 (1.7949) |
| 5 | iter04 | base_cost | prod | 0.0 → 0.0 | no | REJECT | 1.7949 → 1.7949 (1.7949) |
| 6 | iter05 | net_quote | bc-rc | 0.0 → 0.0 | no | REJECT | 1.7949 → 2.3077 (1.7949) |
| 7 | iter06 | net_quote | bc*bc-rc | 0.0 → 0.0 | no | REJECT | 1.7949 → 0.0 (1.7949) |
| 8 | iter07 | risk_charge | sum | 0.0 → 0.0 | no | REJECT | 1.7949 → 0.7692 (1.7949) |
| 9 | iter08 | risk_charge | cy*(cl+cr) | 0.0 → 0.0 | no | REJECT | 1.7949 → 0.0 (1.7949) |
| 10 | iter09 | base_cost | fs*(fs-br) | 0.0 → 0.0 | no | REJECT | 1.7949 → 0.0 (1.7949) |

Final active workflow: `fleet_quote_v3` = `(base_cost: prod, risk_charge: cl*(cr-cy), net_quote: rc+bc*rc)`; accepted changes = 1. All gate/holdout exposures = 1; audit exposure = 0; diagnostic exposure = 1 (bootstrap only).

## Requested answers

- **Did the proposer find and ship fixes for the new harder tasks?** Yes, one. Iteration 2 shipped a generated-task fix: `net_quote` changed to `rc+bc*rc`, lifting the generated gate battery from 0.0 to 100.0 and passing the generated holdout.
- **Metabolism exists?** Yes — `generated_task_fixes_shipped = 1`, so the autonomous loop metabolized at least one harder generated task.
- **Does it still loop on repeats?** Yes, mildly. Iteration 3 repeated the same proposal as iteration 2 (`net_quote: rc+bc*rc`), this time after a SHIP, and was rejected for no net gain. Repeat-after-rejected iterations: none; repeat-any iterations: [3].
- **Does the audit battery on the original chain stay clean while new tasks get solved?** No. The iteration-2 shipped fix regressed 8 original audit tasks (`A-11, A-14, A-20, A-22, A-35, A-36, A-40, A-44`), and final active audit score fell to 1.7949%. The generated-task gain came with an original-chain regression.
- **RSI:** partial. The closed autonomous loop demonstrated metabolism (one generated-task fix shipped), but it repeated a proposal at iteration 3 and the shipped fix broke the original audit chain. It is not healthy recursive improvement yet.

## Range contracts

Generated tasks use exact per-task contracts. Across all runs the observed global ranges were base_cost -400..3200, risk_charge -960..2262, net_quote -1160040..1920600; these exceeded the original global contract, but each generated task was checked against its own sealed contract. The gate correctly reported `RANGE_VIOLATION` on rejected iterations where candidate intermediates left the task contract.

## Files

- `generated_difficulty_loop.py` — harness
- `generated_stream.json` / `generated_stream.sha256` — generator spec, all generated tasks, hashes
- `archive/iter01_reject.json` … `archive/iter10_reject.json` + `.sha256`
- `archive/manifest.json` — proposals, decisions, exposures, repeats, RSI verdict
- `proposals.jsonl`, `iterations.jsonl`, `commands.jsonl`, `commands.log`, `RESULTS.txt`, `run.log`
