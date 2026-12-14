#!/usr/bin/env python3
"""Compare actual local S start/finish CLI runs in isolated temporary projects."""
from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "run_harness.py"


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def command(args: list[str], cwd: Path) -> tuple[dict, float]:
    started = time.perf_counter()
    result = subprocess.run([sys.executable, str(CLI), *args], cwd=cwd,
                            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            check=False)
    elapsed = (time.perf_counter() - started) * 1000
    if result.returncode not in (0, 1):
        raise RuntimeError(f"CLI failed ({result.returncode}): {result.stdout}\n{result.stderr}")
    try:
        return json.loads(result.stdout), elapsed
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"CLI did not return JSON: {result.stdout}\n{result.stderr}") from exc


def run_policy(policy: str, repeat: int) -> dict:
    starts: list[float] = []
    finishes: list[float] = []
    total: list[float] = []
    outcomes: dict[str, int] = {}
    call_evidence: dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix="effort-router-bench-") as temp:
        project = Path(temp)
        subprocess.run(["git", "init", "-q", str(project)], check=True)
        subprocess.run(["git", "-C", str(project), "config", "user.email", "bench@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(project), "config", "user.name", "Harness benchmark"], check=True)
        readme = project / "README.md"
        readme.write_text("baseline wording\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(project), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(project), "commit", "-qm", "baseline"], check=True)
        for index in range(repeat):
            task_id = f"{policy}-{index:03d}"
            started_at = time.perf_counter()
            start_result, start_ms = command(
                ["start", task_id, "Correct a README wording typo", "--allow", "README.md",
                 "--policy", policy], project)
            readme.write_text(f"updated wording trial {index}\n", encoding="utf-8")
            finish_result, finish_ms = command(
                ["finish", task_id, "--wording-compared"], project)
            starts.append(start_ms)
            finishes.append(finish_ms)
            total.append((time.perf_counter() - started_at) * 1000)
            outcomes[finish_result["status"]] = outcomes.get(finish_result["status"], 0) + 1
            for phase, result in (("start", start_result), ("finish", finish_result)):
                calls = result.get("calls", {})
                for key in ("harness_models", "harness_agents", "external_models", "external_agents"):
                    value = calls.get(key, "unknown")
                    label = f"{phase}.{key}={value}"
                    call_evidence[label] = call_evidence.get(label, 0) + 1
    return {
        "trials": repeat,
        "start_ms": {"p50": round(statistics.median(starts), 3), "p95": round(percentile(starts, .95), 3)},
        "finish_ms": {"p50": round(statistics.median(finishes), 3), "p95": round(percentile(finishes, .95), 3)},
        "start_finish_ms": {"p50": round(statistics.median(total), 3), "p95": round(percentile(total, .95), 3)},
        "finish_statuses": outcomes,
        "call_evidence_trials": call_evidence,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.repeat < 30:
        parser.error("--repeat must be at least 30")
    report = {
        "benchmark": "local S start/finish CLI policy comparison",
        "date_utc": time.strftime("%Y-%m-%d", time.gmtime()),
        "trial_count_per_policy": args.repeat,
        "policies": {policy: run_policy(policy, args.repeat) for policy in ("legacy", "router")},
        "limitations": [
            "Temporary project contains a single README and measures documentation-only S work.",
            "Sequential warm-cache process timings include Python startup and local filesystem effects.",
            "External model and agent calls are unobservable to this CLI and therefore remain unknown; zero applies only to harness-initiated calls.",
            "This benchmark does not validate code-test selection latency, cold cache, concurrent runs, or production repository scale.",
        ],
    }
    encoded = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    sys.stdout.write(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
