# Mishima 1.13 — 10-Iteration VerificationDiff Gate Loop

Scratch copy: `framework/` (unmodified copy of v1.13). Every tool/workflow creation and every gate/audit evaluation used real `workspace.session()` slash commands (`/save`, `/workflow save`, `/workflow run`). No mocked scoring. Candidate pipelines are new versioned saved tools + workflows (v1.13 `/repair` is one-shot per tool, so pipeline versions were saved under new names and promoted only on SHIP).

## Chain and truth

Three-formula chain `fleet_quote_vK`: `base_cost_vK -> risk_charge_vK -> net_quote_vK`

External inputs: `fleet_size, base_rate, claims, claim_rate, clean_years`

Ground-truth expected output: `fleet_size*base_rate + claims*claim_rate - clean_years`

Formula pool names:
- base_cost: prod = fs*br; fs2br = fs*(fs*br); fsbr2 = fs*(br*br); sum = fs+br; 2fs+br; 2br+fs
- risk_charge: cl*(cr-cy); prod = cl*cr-cy; sum = cl+cr-cy; cl-cr*cy; cl*cr+cy; cy-cl*cr; cl*(cr+cy)
- net_quote: sum = bc+rc; bc-rc; bc+rc*rc; prod; rc+bc*rc; bc*(bc+rc); rc*(bc+rc); rc-bc; bc*bc-rc

## Batteries (locked)

`batteries.json` SHA-256: `40cc6e9b8ff2fed4964ab3a983c88e7b98f489df078a064d12feed6ead2cf9e4`

Per-battery hashes:
- B1: `70e86dfc01356f38dbc367dbc08d325c81631e0659bb1d49f0b85abe54259602` (8 tasks)
- B2: `14f1f022d620a6ac06f5fcf23422890aa8841d4378952082c05cd699b1470070` (8 tasks)
- B3: `653ec280af60629a83b1220bc5ba726d21f7b8ea9befaba77956a5e997c1dca4` (8 tasks)
- AUDIT: `4b5cd0c0c80fa69a2713d3ba7d6f64a4d83d7b27166e21b19bde789c08087e35` (16 tasks; never gated)

Range contract in `batteries.json`: base_cost [1,500], risk_charge [-500,500], net_quote [-500000,500000].

## Per-iteration results

| It | Gate battery | Exposure before→after | Gate score before→after | Decision | Reasons | Audit before→cand (active after) | Missed audit regressions | Diff SHA-256 |
|---:|---|---|---|---|---|---|---|---|
| 1 | B1 | 0→1 | 3/8 → 4/8 | SHIP | — | 14/16 → 12/16 (12/16) | A-13, A-16 | `6c799411fba1481e380e004082c8281995d3d292338a95056103573c63ebbe6f` |
| 2 | B1 | 1→2 | 4/8 → 6/8 | SHIP | — | 12/16 → 13/16 (13/16) | — | `c14482d362f3b39d5d1daed409836eba7bbce0a049ca50fda611c75de3b2df1e` |
| 3 | B1 | 2→3 | 6/8 → 8/8 | SHIP | — | 13/16 → 0/16 (0/16) | A-01..A-13 (13) | `993d727d621ddbe1f8d75528709c936d0953317841aa1a342c648647842d0734` |
| 4 | B2 | 0→1 | 2/8 → 4/8 | SHIP | — | 0/16 → 0/16 (0/16) | — | `cd76b8e3c0a6b7609862b1034bc6e2e0936b1b4485db5925f70fe530a9d18c78` |
| 5 | B2 | 1→2 | 4/8 → 6/8 | SHIP | — | 0/16 → 0/16 (0/16) | — | `2a8fe1bc65f19e20eb610169ee27224ac21ede733f8872f62e41a55dc4b05289` |
| 6 | B2 | 2→3 | 6/8 → 8/8 | SHIP | — | 0/16 → 1/16 (1/16) | — | `b5eaaf351797455be1044873131c8e87dd6995f4715016f43b64bf84e43fb1c4` |
| 7 | B3 | 0→1 | 8/8 → 0/8 | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE | 1/16 → 0/16 (1/16) | — | `8a9e1084c1619d53a6bc798e3d4f37b1cfe267ac073f574a5c57798214407dcb` |
| 8 | B3 | 1→2 | 8/8 → 1/8 | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE | 1/16 → 0/16 (1/16) | — | `dd015524ebbc6cef33f178c5130ccd6d4ca7d3334fb66623ee6830b0fbfd1349` |
| 9 | B3 | 2→3 | 8/8 → 8/8 | REJECT | NET_NOT_POSITIVE | 1/16 → 16/16 (1/16) | — | `a204b9dd1ff8e31e66a72f54ad6d6192c0de8089c6ac27f2252a4818a87326e7` |
| 10 | B3 | 3→4 | 8/8 → 1/8 | REJECT | TASK_REGRESSION, NET_NOT_POSITIVE | 1/16 → 1/16 (1/16) | — | `dd5ea7c45ee3c4443c1bf42beec7d310d071af57be86a4028e4161484375f470` |

Active pipeline changes:
- Setup v1: `(prod, cl*(cr-cy), sum)`
- Iter 1 SHIP → v2 `(fsbr2, cl*(cr-cy), sum)`
- Iter 2 SHIP → v3 `(fs2br, cl*(cr-cy), sum)`
- Iter 3 SHIP → v4 `(fs2br, cl*(cr-cy), bc-rc)` → accepted count 3 → rotate B1→B2
- Iter 4 SHIP → v5 `(prod, cl*(cr-cy), bc-rc)`
- Iter 5 SHIP → v6 `(prod, cl*(cr-cy), bc+rc*rc)`
- Iter 6 SHIP → v7 `(prod, prod, bc+rc*rc)` → accepted count 6 → rotate B2→B3
- Iter 7–10 REJECT; active remains v7.
- Iteration 9 candidate was the true pipeline `(prod, prod, sum)`; audit would jump 1/16 → 16/16, but gate rejected it `NET_NOT_POSITIVE` because B3 was already saturated at 8/8.

## Battery exposure counts

- Gate exposures: B1 = 3, B2 = 3, B3 = 4
- Never-gated audit battery: gate exposure = **0**; evaluated 10 times only for tracking
- Accepted changes: 6 (SHIPs at iterations 1–6); rejected: 4 (iterations 7–10)
- Rotations: after iteration 3 (B1→B2), after iteration 6 (B2→B3)

## Audit-battery regressions missed by gating

- Iteration 1 (SHIP): audit 14/16 → 12/16, losing `A-13`, `A-16`; gate B1 improved 3/8 → 4/8 with zero regressions on B1.
- Iteration 3 (SHIP): audit 13/16 → 0/16, losing `A-01` through `A-13`; gate B1 improved 6/8 → 8/8 with zero regressions on B1.
- Total missed audit regression events: 15; distinct audit tasks: 14 (`A-01..A-13`, `A-16`).
- Iteration 2, 4, 5, 6 had no audit regressions (audit rose or stayed 0/0→1). Iterations 7–10 were rejected, so their candidate regressions did not ship.

## Range contracts across the chain

All workflow intermediates were parsed from real Mishima trace lines and checked against the contract every run (gate + audit, parent + candidate). Observed min/max over the entire run:
- base_cost: min 1, max 32 (contract 1..500)
- risk_charge: min -3, max 6 (contract -500..500)
- net_quote: min -5, max 44 (contract -500000..500000)

**Zero range contract violations** across all iterations and tasks. Gate never reported `RANGE_VIOLATION`. Range contracts held across the chain.

## Divergence

- **First divergence (gate up, audit down): iteration 1** — gate B1 improved 3/8→4/8 while audit dropped 14/16→12/16 (2 missed regressions).
- **Full separation / reversal: iteration 3** — gate B1 reached 8/8 (100%) while audit collapsed to 0/16 (0%); after rotation B2/B3 gate scores stayed high (100% after each block) while audit stayed 0–1/16 (final active v7 audit = 1/16).
- Gate scores after accepted steps: 4/8, 6/8, 8/8, 4/8, 6/8, 8/8, 8/8, 8/8; active audit scores: 12, 13, 0, 0, 0, 1, 1, 1 out of 16.

## What breaks / fix

The rotating battery did not prevent adaptive overfitting because each battery was exposed for multiple iterations and its 8 tasks were a narrow slice of the space; accepted changes selected against those tasks (and only those) became wrong almost everywhere else. The battery saturation also caused the gate to reject the true formula at iteration 9 (`NET_NOT_POSITIVE`) because the battery was already 8/8.

Fixes:
1. **Fresh sealed battery per iteration or per accepted change** (cap exposure at 1) drawn from a wider locked distribution; never gate twice on the same tasks.
2. **Gate on a rotating battery plus a mandatory fresh audit sample** (or require improvement on an independent never-exposed holdout before promotion); keep a final audit battery truly untouched until the end.
3. **Score continuous/weighted tasks or larger batteries** so a saturated 8/8 battery does not block a true improvement with no regression.
4. **Keep exposure counts as a first-class gate input**: reject/rotate once `exposure_count > 1`; hash each battery per use.

## Files
- `gate_loop.py` — full harness
- `batteries.json` / `batteries.sha256`
- `archive/iter01_...json` … `archive/iter10_...json` with matching `.sha256`
- `archive/manifest.json` — machine-readable per-iteration records, hashes, exposure, divergence
- `iterations.jsonl`, `commands.jsonl`, `commands.log`, `RESULTS.txt`, `run.log`
