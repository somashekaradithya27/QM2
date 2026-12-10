"""Shared, independently verified routing entry point and local CLI."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from solver import BENCHMARK_TIME, solve
from vrp import InputError, audit_routes, parse_vrp


def calculate(instance, *, capacity=None, time_limit=BENCHMARK_TIME):
    result = solve(instance, capacity=capacity, time_limit=time_limit)
    audit = None if result.routes is None else audit_routes(instance, result.routes, result.capacity)
    if audit is not None:
        if not audit.feasible:
            raise RuntimeError("Independent route validation failed. " + " ".join(audit.errors))
        if audit.distance != result.distance:
            raise RuntimeError("The solver distance disagrees with independent verification.")
    return result, audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance", type=Path, nargs="+", help="One or more standard EUC_2D CVRP files")
    parser.add_argument("--summary", action="store_true", help="Print results without listing every stop")
    parser.add_argument("--scenario-capacity", type=int, help="Use a different capacity for a scenario")
    parser.add_argument("--trial-seconds", type=float, help="Shorten the local run for development checks")
    args = parser.parse_args()
    exit_code = 0
    for path in args.instance:
        try:
            instance = parse_vrp(path.read_bytes())
            result, audit = calculate(
                instance,
                capacity=args.scenario_capacity,
                time_limit=BENCHMARK_TIME if args.trial_seconds is None else args.trial_seconds,
            )
        except (InputError, OSError, ValueError, RuntimeError) as exc:
            parser.exit(1, f"{path.name}: {exc}\n")
        output = {
            "instance": instance.name,
            "customers": instance.customer_count,
            "mode": ("scenario" if args.scenario_capacity is not None
                     else "trial" if args.trial_seconds is not None else "benchmark"),
            **asdict(result),
            "feasible": audit is not None,
            "vehicles": len(audit.routes) if audit is not None else None,
        }
        if args.summary:
            del output["routes"]
            del output["improvements"]
        print(json.dumps(output), flush=True)
        if audit is None:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
