# Mishima 1.13 — 20-Iteration Nested-Branch Gate Loop on Fresh Streams (3 Seeds)

This experiment tests the expanded proposal space over 20 iterations with nested and multi-branch candidates on **fresh generated streams**. It uses the real Mishima `workspace.session()` slash commands (`/save`, `/workflow save`, `/workflow run`), not a mock scorer. No human repair step is allowed.

## What changed from the pending harness

The original pending `nested_branch_loop.py` was not runnable and contained path/name assumptions from the 10-iteration experiment. Fixes applied before running:

- fixed the generator-expression syntax error in `router_depth`;
- fixed unique tool/workflow names per candidate so repeated iterations cannot collide with already-saved tools;
- fixed stage classification for custom tool names (e.g. `ne_iter01_build_base_cost` was previously misclassified as `net_quote`; that produced false range violations);
- fixed branch state recording so the active router records a workflow label after a branch ships;
- changed `batteries_for_iteration` from cycling 10 batteries to using 20 unique gate and 20 unique holdout batteries;
- fixed the complexity metric so "harder to follow after 10" only triggers when depth/branch count actually exceeds the first 10 iterations.

## Fresh generated streams

Each seed has its own locked stream: 20 gate batteries (32 tasks each), 20 independent holdout batteries (32 tasks each), one diagnostic battery, and the original 48-task audit battery. Every generated battery is exposed exactly once. Target formulas are generated on the same wider input ranges (`fleet_size/base_rate/claims/claim_rate 1..40`, `clean_years 0..30`) with 1 or 2 stages changed from the active pipeline, and every task is filtered so the active pipeline fails by construction.

| Seed | Stream SHA-256 | Audit |
|---|---|---|
| 20261225 | `c47b02685d86eed12e48c3c1dda873b60e454a27a2e24150fa16be1a54b543ec` | original 48-task battery, baseline 13.8462% |
| 20261226 | `8cf765d6f472a9168f9248291bd47b5bcf28edd778f41e67516a02eb2dc9de6c` | same |
| 20261227 | `37545f01cf57268f27b31b40855abee7e920de72b084bfc771fc2bce4a5fc790` | same |

## Results

| Seed | Proposals | Shipped | Shipped types | Generated gate | Holdout | Audit initial → final | Audit regressions | Deepest router depth | Range violations |
|---|---:|---:|---|---|---|---|---:|---:|---:|
| 20261225 | 20 | 20 | 20 × nested_branch | 0.0 → 100.0 | 100.0 | 13.8462 → 13.8462 | 0 | 2 | 0 |
| 20261226 | 20 | 20 | 20 × nested_branch | 0.0 → 100.0 | 100.0 | 13.8462 → 13.8462 | 0 | 2 | 0 |
| 20261227 | 20 | 20 | 20 × nested_branch | 0.0 → 100.0 | 100.0 | 13.8462 → 13.8462 | 0 | 2 | 0 |

Aggregate: **60 iterations, 60 nested-branch ships, 0 human steps, 0 audit regressions, 0 range violations.** On every iteration across all three seeds, the audit score was exactly the baseline 13.8462%, and the audit path resolved to the original `fleet_quote_v1` workflow.

## Per-seed details

- **Human steps:** 0.
- **Generated gate after each ship:** 100.0% (all 32 gate tasks pass on every shipped iteration).
- **Holdout after each ship:** 100.0% (all 32 holdout tasks pass).
- **Audit exact at baseline every iteration:** true for all three seeds.
- **Audit path clear at the end:** true for all three seeds (`fleet_quote_v1`).
- **Overwrite fallback:** false for all three seeds; overwrite candidates failed the old-behavior pre-check and were rejected before scoring when considered.
- **Candidate types considered each iteration:** overwrite, new_tool, add_stage, single_branch, nested_branch, multi_branch.
- **Chosen type each iteration:** nested_branch in all 60 iterations.
- **Repeated rejected proposals:** none (`repeat_iterations_after_rejected = []` in all seeds). The `repeat_iterations_any` flags (e.g. iterations 11/19 for seed 20261225) are the same nested-branch type and target-formula pair occurring under a *new* fresh battery, not a stuck rejected-proposal loop.
- **Complexity metric:** no post-10 complexity increase under the depth/branch-count definition; depth and branch count stayed constant at 2 and 3 respectively.

## What this does and does not show

**Shows:** on three independent fresh 20-battery streams, the autonomous loop shipped 20 nested-branch changes per run, solved all generated gate/holdout tasks, preserved the original audit battery exactly, and kept the audit path inspectable. This replicates and extends the 10-iteration expanded-proposal result beyond a single stream.

**Does not show:** cumulative deep nesting. The selected `nested_branch` template has router depth 2, and each iteration replaces the active router with a new depth-2 router rather than adding another layer. The run therefore tests the depth-2 nested template across 20 fresh iterations, not an ever-deepening workflow. It also does not test heterogeneous branch targets (different leaves compute the same target formula), human followability thresholds, model-weight self-modification, or general RSI.

The structure score used by the proposer favors nested_branch over single_branch/multi_branch, so "20 × nested_branch" is the expected selection under this harness, not independent evidence that nested depth was necessary to solve the tasks. A stronger next test would require branch-dependent targets and/or cumulative depth, with the same gate.

## Files

- `nested_branch_loop.py` — runnable 20-iteration harness.
- `generated_stream_fresh20.json` / `generated_stream_fresh20.sha256` — seed 20261225 stream.
- `seeds/seed-20261226/` and `seeds/seed-20261227/` — independent replications with their own streams and archives.
- `archive/manifest.json` — per-iteration decisions, exposures, ranges and verdict.
- `archive/iter01_ship.json` … `iter20_ship.json` + `.sha256`.
- `commands.log`, `commands.jsonl`, `iterations.jsonl`, `proposals.jsonl`, `RESULTS.txt`.
- `multi_seed_summary.json` — aggregate summary.
