from __future__ import annotations

import argparse
import json
import sys

from .core import analyze, parse_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="flakyguard",
        description="Find flaky tests by comparing JUnit/TestNG XML reports from repeated runs.",
    )
    parser.add_argument("reports", nargs="+", help="JUnit or TestNG XML report files, one per run")
    parser.add_argument("--min-runs", type=int, default=3, help="minimum runs before a test can be called flaky (default 3)")
    parser.add_argument("--json", action="store_true", help="output JSON instead of a table")
    parser.add_argument("--fail-on-flaky", action="store_true", help="exit 1 if any flaky test is found (for CI gates)")
    parser.add_argument("--top", type=int, metavar="N", help="show only the N highest flake scores in the table (default: all)")
    args = parser.parse_args(argv)
    if args.top is not None and args.top < 1:
        parser.error("--top must be a positive integer")

    results = []
    for path in args.reports:
        results.extend(parse_report(path))

    report = analyze(results, min_runs=args.min_runs)
    flaky = [r for r in report if r["flaky"]]

    if args.json:
        print(json.dumps({"flaky": flaky, "all": report}, indent=2))
    else:
        if not flaky:
            print(f"No flaky tests found across {len(args.reports)} report(s).")
        else:
            print(f"{'FLAKE':<7}{'PASS':<6}{'FAIL':<6}TEST")
            for r in flaky[: args.top]:
                print(f"{r['flake_score']:<7}{r['passes']:<6}{r['fails']:<6}{r['name']}")
            print(f"\n{len(flaky)} flaky test(s) out of {len(report)} tracked.")

    return 1 if (args.fail_on_flaky and flaky) else 0


if __name__ == "__main__":
    sys.exit(main())
