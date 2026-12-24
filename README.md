# Mishima Genesis

Mishima Genesis is a local-first, deterministic arithmetic workflow engine and chat app. It began as a project to grade other frameworks and later became a testbed for verification-first recursive self-improvement (RSI) research.

This repository contains the actual working framework and the evidence behind the paper **Improving Without Forgetting**.

**Read the whitepaper:** [Improving Without Forgetting (PDF)](WHITEPAPER.pdf)

## What is in this repository

- `WHITEPAPER.pdf` - the current paper. The canonical copy is also published in the [Whitepapers repository](https://github.com/twaai/Whitepapers).
- `framework/` - the working Mishima Genesis framework used in the experiments. It needs Python 3.12 and uses the standard library only. Its offline tools require no model, network, or API key. Saved formulas, workflows, independent tests, version history, staged repairs, rollback and provenance are stored in a local SQLite database created at runtime.
- `rsi-proof/` - the autonomous loop harnesses, locked generated task streams, archived per-iteration decisions, command logs, experiment reports, and a verifier. It covers the mandatory-audit-gate experiment, the expanded-proposal experiment that broke the ceiling, and the 20-iteration nested-branch replication across three fresh streams.

## What the proof shows - and what it does not

On exact integer arithmetic workflows, the expanded-proposal experiment produced 10 autonomous proposals and shipped 9 changes, all of them branches (iterations 1 and 3-10). Generated gate scores moved from 0% to 100% on shipped iterations, the independent holdout passed, and the original 48-task audit battery stayed exactly at its baseline of 13.8462% with zero regressions. No human repair step was used.

The mandatory-audit-gate run with only single-formula overwrites shipped 0 changes. A candidate that solved the generated tasks was rejected because it also regressed 8 original audit tasks.

A follow-up ran 20 iterations on three independent fresh streams (seeds 20261225, 20261226 and 20261227), each with 20 gate and 20 holdout batteries exposed exactly once. Every run shipped 20 nested-branch changes, generated gate and holdout scores reached 100%, the audit battery stayed exactly at 13.8462% on every iteration, and there were zero audit regressions and zero range violations. Across the three seeds: 60 iterations, 60 nested-branch ships, 0 human steps. Router depth stayed at 2; cumulative deeper nesting and branch-dependent target formulas were not tested.

The gate checks:

- old-stage outputs on every audit input match before scoring;
- no per-task regressions and a positive weighted net gain on the generated gate;
- sealed range contracts for intermediate and final values;
- an independent holdout with no regressions or range violations;
- the original audit battery at or above baseline with zero per-task regressions.

This is a demonstration on exact arithmetic formulas, not on model weights, natural-language reasoning, open-ended code, or general reasoning self-rewrites. It does not show that RSI has been achieved, and it does not claim that Mishima Genesis will be the project that achieves it. The proposer searches a finite rule-based space, the branch selector is provided by the harness, the audit battery has 48 tasks, and the nested runs kept router depth at 2 rather than building deeper cumulative nesting. Read the paper and `rsi-proof/README.md` for the full limits.

## Run the framework

Requirements: Python 3.12, standard library only. From this repository:

```powershell
cd framework
python -B dashboard.py --no-browser
```

On Windows you can also double-click `framework/Start Mishima Genesis.cmd`. Keep the terminal open and open the local URL it prints. Stop it with Ctrl+C.

Tests, run as separate processes:

```powershell
cd framework
python -B -m unittest
python -B -m unittest discover -s app
```

No hosted service, model, or credentials are required for the offline framework. The optional Model chat path reads provider settings from environment variables; no keys are included in this repository.

## Verify the RSI evidence

```powershell
cd rsi-proof
python -B verify_evidence.py
```

The verifier checks the locked generated streams, every archived diff hash, the framework file manifest, and the headline values in all manifests. It does not need to run Mishima.

To rerun an experiment (it rewrites that experiment's `archive/`, `data/` and `state/` directories, so copy the folder first if you want to keep the archived run):

```powershell
cd rsi-proof
python -B expanded-proposal/expanded_proposal_loop.py
python -B audit-gate/audit_gated_stream_loop.py
python -B nested-20/nested_branch_loop.py
```

All three scripts default to the local `framework/` folder. Set `MISHIMA_SCRATCH` to another clean copy of the framework if needed.

## Safety and data hygiene

This release contains no local database, chat history, API keys, credentials, or personal user data. It does not execute arbitrary code: saved formulas are stored and evaluated as data. The optional Model chat path sends text only after confirmation and has no tool permissions. This is an arithmetic workflow and chat framework, not a cyber or weapons tool.

No open-source license has been added yet. The code is public for inspection, testing, and review; contact the author about reuse or collaboration.

## Provenance and assistance

Mishima Genesis and the experiments reported here were developed with AI assistance from DeepSeek V4.1 Flash 1214, Codex, and Astra 6.3.

The whitepaper was written by Zeshan Rafiq (twaai). The original framework and proof bundle were produced from the local build used for the experiments; local paths in copied reports and manifests were replaced with repository-relative references. Archived per-iteration JSON files and their hashes were left unchanged.
