#!/usr/bin/env python3
"""Verify the archived RSI proof bundle without running Mishima."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
EXPECTED_STREAM_SHA = "30b30228c26a87550606f017301819aee9501f9f8578b42a199200a6bdf5ef82"
EXPECTED_FRESH_STREAMS = {
    "nested-20": "c47b02685d86eed12e48c3c1dda873b60e454a27a2e24150fa16be1a54b543ec",
    "seeds/seed-20261226": "8cf765d6f472a9168f9248291bd47b5bcf28edd778f41e67516a02eb2dc9de6c",
    "seeds/seed-20261227": "37545f01cf57268f27b31b40855abee7e920de72b084bfc771fc2bce4a5fc790",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_archive(exp_dir: Path) -> list[str]:
    errors = []
    archive = exp_dir / "archive"
    diffs = sorted(p for p in archive.glob("*.json") if p.name != "manifest.json")
    if len(diffs) < 10:
        errors.append(f"{exp_dir.name}: expected at least 10 archived diffs, found {len(diffs)}")
    for p in diffs:
        sha_file = p.with_name(p.name + ".sha256")
        if not sha_file.exists():
            errors.append(f"{exp_dir.name}: missing hash file for {p.name}")
            continue
        expected = sha_file.read_text(encoding="utf-8").split()[0].strip().lower()
        actual = sha256(p)
        if actual != expected:
            errors.append(f"{exp_dir.name}: hash mismatch for {p.name}")
    return errors


def check_manifest(exp_dir: Path, mode: str) -> list[str]:
    errors = []
    manifest = json.loads((exp_dir / "archive" / "manifest.json").read_text(encoding="utf-8"))
    checks = {
        "generated_stream_sha256": EXPECTED_STREAM_SHA,
        "proposals_generated": 10,
        "human_steps": 0,
        "initial_audit_score_pct": 13.8462,
        "final_audit_score_pct": 13.8462,
        "audit_clean": True,
    }
    if mode == "expanded":
        checks.update({
            "generated_task_fixes_shipped": 9,
            "shipped_types": ["branch"] * 9,
            "explores_new_space": True,
            "stuck_proposing_overwrites": False,
        })
    else:
        checks.update({
            "generated_task_fixes_shipped": 0,
            "shipped_audit_regressions": {},
        })
    for key, expected in checks.items():
        actual = manifest.get(key)
        if actual != expected:
            errors.append(f"{exp_dir.name}: manifest {key} = {actual!r}, expected {expected!r}")
    if manifest.get("generated_stream_sha256") != EXPECTED_STREAM_SHA:
        errors.append(f"{exp_dir.name}: generated stream hash does not match locked stream")
    iterations = manifest.get("iterations", [])
    if len(iterations) != 10:
        errors.append(f"{exp_dir.name}: expected 10 manifest iterations, found {len(iterations)}")
    for it in iterations:
        diff_file = it.get("diff_file")
        expected = it.get("diff_sha256")
        if not diff_file or not expected:
            errors.append(f"{exp_dir.name}: iteration {it.get('iteration')} is missing diff reference")
            continue
        p = exp_dir / diff_file
        if not p.exists():
            errors.append(f"{exp_dir.name}: selected diff missing: {diff_file}")
        elif sha256(p) != expected.lower():
            errors.append(f"{exp_dir.name}: selected diff hash mismatch: {diff_file}")
    return errors


def check_nested_run(run_dir: Path, expected_stream_sha: str) -> list[str]:
    errors = check_archive(run_dir)
    stream = run_dir / "generated_stream_fresh20.json"
    sha_file = run_dir / "generated_stream_fresh20.sha256"
    if not stream.exists() or sha256(stream) != expected_stream_sha:
        errors.append(f"{run_dir.name}: nested stream SHA-256 mismatch")
    if not sha_file.exists() or sha_file.read_text(encoding="utf-8").strip().lower() != expected_stream_sha:
        errors.append(f"{run_dir.name}: nested stream hash file mismatch")
    manifest = json.loads((run_dir / "archive" / "manifest.json").read_text(encoding="utf-8"))
    checks = {
        "generated_stream_sha256": expected_stream_sha,
        "proposals_generated": 20,
        "human_steps": 0,
        "generated_task_fixes_shipped": 20,
        "shipped_types": ["nested_branch"] * 20,
        "initial_audit_score_pct": 13.8462,
        "final_audit_score_pct": 13.8462,
        "audit_clean": True,
        "audit_exact_baseline_all_iterations": True,
        "shipped_gate_100_after_ship": True,
        "deepest_nested_branch": 2,
        "audit_path_clear": True,
        "fell_back_to_overwrites": False,
        "repeat_iterations_after_rejected": [],
    }
    for key, expected in checks.items():
        actual = manifest.get(key)
        if actual != expected:
            errors.append(f"{run_dir.name}: nested manifest {key} = {actual!r}, expected {expected!r}")
    iterations = manifest.get("iterations", [])
    if len(iterations) != 20:
        errors.append(f"{run_dir.name}: expected 20 nested iterations, found {len(iterations)}")
    for it in iterations:
        diff_file = it.get("diff_file")
        expected = it.get("diff_sha256")
        if not diff_file or not expected:
            errors.append(f"{run_dir.name}: nested iteration {it.get('iteration')} missing diff reference")
            continue
        p = run_dir / diff_file
        if not p.exists() or sha256(p) != expected.lower():
            errors.append(f"{run_dir.name}: nested selected diff mismatch: {diff_file}")
    over = [k for k, v in manifest.get("battery_exposure_total", {}).items()
            if k not in ("AUDIT", "DIAG") and v != 1]
    if over:
        errors.append(f"{run_dir.name}: batteries exposed more than once: {over}")
    return errors


def check_framework_manifest() -> list[str]:
    errors = []
    manifest = ROOT / "framework-manifest.sha256"
    if not manifest.exists():
        return ["framework-manifest.sha256 is missing"]
    count = 0
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        expected, rel = line.split("  ", 1)
        path = REPO / rel
        if not path.exists():
            errors.append(f"framework file missing: {rel}")
        elif sha256(path) != expected.lower():
            errors.append(f"framework hash mismatch: {rel}")
        count += 1
    if count == 0:
        errors.append("framework manifest is empty")
    return errors


def main() -> int:
    errors = []
    stream = ROOT / "generated_stream.json"
    if sha256(stream) != EXPECTED_STREAM_SHA:
        errors.append("generated_stream.json SHA-256 mismatch")
    sha_file = ROOT / "generated_stream.sha256"
    if sha_file.read_text(encoding="utf-8").strip().lower() != EXPECTED_STREAM_SHA:
        errors.append("generated_stream.sha256 does not contain the locked hash")

    for exp_name, mode in (("expanded-proposal", "expanded"), ("audit-gate", "audit")):
        exp_dir = ROOT / exp_name
        errors.extend(check_archive(exp_dir))
        errors.extend(check_manifest(exp_dir, mode))

    nested_root = ROOT / "nested-20"
    for rel, expected_sha in EXPECTED_FRESH_STREAMS.items():
        run_dir = nested_root if rel == "nested-20" else nested_root / rel
        errors.extend(check_nested_run(run_dir, expected_sha))

    errors.extend(check_framework_manifest())

    if errors:
        print("FAILED")
        for e in errors:
            print(" -", e)
        return 1
    print("OK: archived RSI evidence verified")
    print("  locked generated stream:", EXPECTED_STREAM_SHA)
    print("  expanded-proposal: 10 proposals, 9 branch ships, audit 13.8462% -> 13.8462%, 0 regressions")
    print("  audit-gate:        10 proposals, 0 ships, audit 13.8462% -> 13.8462%")
    print("  nested-20:         3 fresh streams, 60 iterations, 60 nested-branch ships, audit 13.8462% each, depth 2")
    print("  all archived diff hashes, manifests and framework file hashes match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
