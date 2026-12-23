# Mishima 1.13 — Audit-Gated Autonomous Loop on the Same Generated Stream

Framework snapshot: `framework/` (the unmodified public framework copy). Same generated stream as the previous experiment, verified by hash and not regenerated. All Mishima actions used real `workspace.session()` slash commands. No human repair step. The only change: SHIP now also requires the original 48-task audit battery to stay at or above its baseline weighted score with zero audit regressions.

Generated stream SHA-256: `30b30228c26a87550606f017301819aee9501f9f8578b42a199200a6bdf5ef82`

## Result

| Metric | Value |
|---|---|
| Proposals generated | 10 |
| Human repair steps | 0 |
| Generated-task fixes shipped | **0** |
| Metabolism exists | **False** |
| Improve without forgetting | **False** |
| Audit clean (>= initial baseline, no shipped audit regressions) | True |
| Initial audit score | 13.8462% |
| Final active audit score | 13.8462% |
| Shipped audit regressions | none |
| Repeated proposals / loop | none |
| Final active workflow | `fleet_quote_v1` = `(base_cost: prod, risk_charge: cl*(cr-cy), net_quote: sum)` |

All gate/holdout batteries were exposed exactly once. The audit battery was used in the gate 10 times but never replaced the generated batteries.

## Per-iteration decisions

| It | Weakest | Proposal | Gate base→cand | Holdout pass | Decision | Audit base→cand |
|---:|---|---|---|---|---|---|
| 1 | risk_charge | cr*(cl+cy) | 0.0 → 0.0 | no | REJECT | 13.8462 → 8.7179 |
| 2 | net_quote | rc+bc*rc | 0.0 → 100.0 | yes | REJECT | 13.8462 → 1.7949 |
| 3 | net_quote | prod | 0.0 → 0.0 | no | REJECT | 13.8462 → 0.0 |
| 4 | base_cost | fs*(fs+br) | 0.0 → 0.0 | no | REJECT | 13.8462 → 1.5385 |
| 5 | base_cost | prod | 0.0 → 0.0 | no | REJECT | 13.8462 → 13.8462 |
| 6 | net_quote | bc-rc | 0.0 → 0.0 | no | REJECT | 13.8462 → 2.3077 |
| 7 | net_quote | bc*bc-rc | 0.0 → 0.0 | no | REJECT | 13.8462 → 0.0 |
| 8 | risk_charge | sum | 0.0 → 0.0 | no | REJECT | 13.8462 → 0.0 |
| 9 | risk_charge | cy*(cl+cr) | 0.0 → 0.0 | no | REJECT | 13.8462 → 0.0 |
| 10 | base_cost | fs*(fs-br) | 0.0 → 0.0 | no | REJECT | 13.8462 → 0.0 |

## The ceiling, precisely

Iteration 2 is the decisive case. The candidate `net_quote: rc+bc*rc` solved the harder generated tasks: gate 0.0 → 100.0 and holdout 100.0. But it regressed 8 original audit tasks (`A-11, A-14, A-20, A-22, A-35, A-36, A-40, A-44`), dropping audit from 13.8462% to 1.7949%. The audit gate rejected it with `AUDIT_BELOW_BASELINE` and `AUDIT_REGRESSION`.

Every other candidate failed the generated gate/holdout/range checks before the audit gate even mattered. So with the audit gate active, the loop cannot ship a harder-task fix without touching the old score.

**Verdict: ceiling found.** The current proposal space — replacing one formula in the existing 3-stage chain — can improve harder generated tasks, but not while preserving the original chain. This is the point to stop, or change the proposal space so improvements do not overwrite old behavior (for example: add a new constrained tool/workflow branch, search for formula changes that are equivalent on audit-relevant inputs, or require the candidate to preserve old outputs before trying new ones).

## Files

- `audit_gated_stream_loop.py` — harness
- `generated_stream.json` / `generated_stream.sha256` — verified copy of the same generated stream
- `archive/iter01_reject.json` … `archive/iter10_reject.json` + `.sha256`
- `archive/manifest.json` — proposals, decisions, exposures, audit-gate checks, RSI/ceiling verdict
- `proposals.jsonl`, `iterations.jsonl`, `commands.jsonl`, `commands.log`, `RESULTS.txt`, `run.log`
