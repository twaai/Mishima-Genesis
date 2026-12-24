# RSI proof bundle

This folder contains the code, locked inputs, archived decisions and logs for the verification-first RSI experiments described in **Improving Without Forgetting**.

## Claim under test

On exact integer arithmetic workflows, an autonomous proposer can improve generated harder tasks without changing old audit behavior when a strict verification gate controls shipping.

- **Audit-gate ceiling (`audit-gate/`):** single-formula overwrites, 10 proposals, 0 shipped. The candidate that solved the generated tasks regressed 8 original audit tasks and was rejected. Audit stayed at 13.8462%.
- **Expanded proposal space (`expanded-proposal/`):** overwrite, new tool, add stage, and branch candidates. 10 proposals, 9 branch changes shipped; generated gate 0% to 100% and holdout passed on shipped iterations; audit stayed at 13.8462% with zero regressions; human steps: 0.

These results are limited to arithmetic formulas in a finite pool. They are not evidence of general RSI or model-weight self-modification.

## Files

- `generated_stream.json` / `generated_stream.sha256` - the one locked generated stream shared by both experiments. SHA-256: `30b30228c26a87550606f017301819aee9501f9f8578b42a199200a6bdf5ef82`.
- `expanded-proposal/` - full expanded-proposal run: patched runnable harness, report, results, iterations, proposals, command logs, and `archive/` with every diff and `.sha256`.
- `audit-gate/` - full mandatory-audit-gate run in the same layout.
- `reports/` - read-only reports from all six experiments in the research sequence.
- `framework-manifest.sha256` - SHA-256 for every file in `framework/` at release time.
- `verify_evidence.py` - verifier for the stream, archive hashes, manifests and framework manifest.

## Verify archived evidence

```powershell
python -B verify_evidence.py
```

This recomputes file and archive hashes and checks that the manifests report the headline results above. A passing run means the archived data is internally consistent; it is not a substitute for reading the code or rerunning it.

## Reproduce an experiment

The harnesses call the real Mishima `workspace.session()` slash commands; they do not use a mock scorer. They expect the framework in `../framework` and the shared stream in this directory. To preserve the archived results, copy this folder (and `../framework`) to a scratch location first.

```powershell
python -B expanded-proposal/expanded_proposal_loop.py
python -B audit-gate/audit_gated_stream_loop.py
```

Each script uses `MISHIMA_SCRATCH` if set, otherwise `../framework`. It creates local SQLite files under that experiment's `state/` directory and rewrites its outputs. The generated stream is loaded and hash-checked, not regenerated.

## Notes on the archive

- Per-iteration JSON diffs and their `.sha256` files are preserved byte-for-byte from the archived run.
- Reports and manifests were edited only to replace local absolute scratch paths with repository-relative language.
- Full command transcripts are included as `commands.log` (human-readable) and `commands.jsonl` (machine-readable).
- The 20-iteration nested/multi-branch harness is mentioned in the paper as prepared but not executed, so it is not included here as a result.
