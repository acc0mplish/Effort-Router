#!/usr/bin/env python3
"""Measure a reproducible P0 repository baseline without model/process calls."""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "scripts/fixtures/policy-baseline.json"
MEASURED_FILES = ("SKILL.md", "GATES.md", "README.md")


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round((len(ordered) - 1) * p)))]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    sizes = {name: {"characters": len((ROOT / name).read_text(encoding="utf-8")),
                    "bytes": (ROOT / name).stat().st_size} for name in MEASURED_FILES}
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True,
                             stdout=subprocess.PIPE).stdout.split(b"\0")
    tracked_paths = [item for item in tracked if item]
    repository_bytes = sum((ROOT / item.decode()).stat().st_size for item in tracked_paths
                           if (ROOT / item.decode()).is_file())
    timings: dict[str, dict[str, float]] = {}
    for label, command in (("intake_gate", [sys.executable, "scripts/intake_gate.py", "--help"]),
                           ("tree_gate", [sys.executable, "scripts/tree_gate.py", "check"])):
        samples = []
        for _ in range(args.repeat):
            start = time.perf_counter()
            result = subprocess.run(command, cwd=ROOT, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, check=False)
            samples.append((time.perf_counter() - start) * 1000)
            if result.returncode not in (0, 1):
                raise RuntimeError(f"{label} baseline command exited {result.returncode}")
        timings[label] = {"samples": len(samples), "p50_ms": round(statistics.median(samples), 3),
                          "p95_ms": round(percentile(samples, .95), 3)}
    report = {
        "baseline_version": 1, "date": time.strftime("%Y-%m-%d", time.gmtime()),
        "commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                  stdout=subprocess.PIPE, check=True).stdout.strip(),
        "policy_source": fixture["source"], "policy_version": fixture["policy_version"],
        "policy_cases": len(fixture["cases"]), "policy_fixture": str(FIXTURE.relative_to(ROOT)),
        "existing_policy_suites": fixture["existing_policy_suites"],
        "additional_model_calls": 0, "additional_agent_processes": 0,
        "repository_size": {"tracked_files": len(tracked_paths),
                            "tracked_bytes": repository_bytes},
        "document_sizes": sizes, "local_check_timings": timings,
        "cache_state": "warm sequential samples; cold filesystem cache was not controllably measured",
        "timing_scope": "sequential subprocess wall time; includes interpreter startup",
        "limitations": ["policy cases freeze existing expectations; no new router exists yet",
                        "timing values are environment-specific and are not budget claims",
                        "cold-cache timing is unavailable without host cache control"],
    }
    output = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
