import argparse
import csv
import json
from io import StringIO
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory

from .core import TestResult, analyze, explain_flaky_test, parse_report
from .core import AllureParseError, TestResult, analyze, parse_report
from .html_report import render_report


def colorize(text: str, color_code: str, use_color: bool) -> str:
    """Format text with ANSI color code unless color is disabled."""
    if not use_color:
        return text
    return f"\033[{color_code}m{text}\033[0m"


def render_markdown(flaky: list[dict]) -> str:
    """Render flaky tests as a GitHub-flavored Markdown table."""
    lines = [
        "| Score | Pass | Fail | Avg duration | Test |",
        "| ---: | ---: | ---: | ---: | --- |",
    ]
    for row in flaky:
        name = str(row["name"]).replace("\\", "\\\\").replace("|", "\\|")
        name = name.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
        lines.append(
            f"| {row['flake_score']} | {row['passes']} | {row['fails']} "
            f"| {row['avg_duration']:.2f}s | {name} |"
        )
    return "\n".join(lines)


def name_pattern(value: str) -> re.Pattern[str]:
    try:
        return re.compile(value)
    except re.error as exc:
        raise argparse.ArgumentTypeError(f"invalid regular expression: {exc}") from exc
def render_ctrf(
    last_run: list[TestResult],
    matching: list[dict],
    report_count: int,
    package_version: str,
) -> str:
    """Report one run, with the cross-run ranking in a CTRF extension."""
    summary = dict.fromkeys(("passed", "failed", "skipped", "pending", "other"), 0)
    tests = []
    for result in last_run:
        milliseconds = result.duration * 1000
        if not math.isfinite(milliseconds) or milliseconds < 0:
            milliseconds = 0
        tests.append({
            "name": result.name or "unknown",
            "status": result.status,
            "duration": milliseconds,
        })
        summary[result.status] += 1
    # Input run timestamps are unavailable; match the junit-to-ctrf convention.
    summary.update(tests=len(tests), start=0, stop=0)
    fields = ("name", "runs", "passes", "fails", "skips", "flake_score", "flaky")
    return json.dumps({
        "reportFormat": "CTRF",
        "specVersion": "0.3.0",
        "results": {
            "tool": {"name": "flakyguard", "version": package_version},
            "summary": summary,
            "tests": tests,
            "extra": {
                "flakyguard.history": {
                    "reportCount": report_count,
                    "tests": [{field: row[field] for field in fields} for row in matching],
                },
            },
        },
    }, indent=2, allow_nan=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="flakyguard",
        description="Find flaky tests by comparing JUnit/TestNG XML or Allure JSON from repeated runs.",
    )
    try:
        package_version = version("flakyguard")
    except PackageNotFoundError:
        from . import __version__ as package_version

    parser.add_argument("--version", action="version", version=f"%(prog)s {package_version}")
    parser.add_argument(
        "reports", nargs="+",
        help="XML reports, Allure *-result.json files or directories (use - once for XML stdin)",
    )
    parser.add_argument("--min-runs", type=int, default=3, help="minimum runs before a test can be called flaky (default 3)")
    parser.add_argument(
        "--min-score",
        type=float,
        default=0.0,
        metavar="SCORE",
        help="only report tests with a score at least SCORE (0 to 1, default 0)",
    )
    parser.add_argument(
        "--min-fails",
        type=int,
        default=None,
        metavar="N",
        help="only report tests that failed at least N times",
    )
    parser.add_argument(
        "--include", type=name_pattern, metavar="REGEX",
        help="only track tests whose full name matches REGEX",
    )
    parser.add_argument(
        "--exclude", type=name_pattern, metavar="REGEX",
        help="ignore tests whose full name matches REGEX",
    )
    parser.add_argument(
        "--top",
        type=int,
        metavar="N",
        help="show only the N highest flake scores (default: show all)",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--csv", action="store_true", help="output matching flaky tests as CSV")
    output.add_argument("--html", type=Path, metavar="PATH", help="write a standalone HTML report")
    output.add_argument("--json", action="store_true", help="output JSON instead of a table")
    output.add_argument("--ctrf", action="store_true", help="output CTRF JSON for the last input report")
    output.add_argument("--markdown", action="store_true", help="output matching flaky tests as a Markdown table")
    parser.add_argument(
        "--output", type=Path, metavar="FILE",
        help="write the table, JSON, CSV, or Markdown report to FILE",
    )
    parser.add_argument("--fail-on-flaky", action="store_true", help="exit 1 if any flaky test is found (for CI gates)")
    parser.add_argument(
        "--max-flaky",
        type=int,
        default=None,
        metavar="N",
        help="exit 1 if more than N flaky tests are found (CI flaky budget)",
    )
    parser.add_argument(
        "--show-all",
        action="store_true",
        help="table also lists stable tests, not only flaky ones",
    )
    parser.add_argument(
        "--sort", choices=("score", "name", "fails", "duration"), default="score",
        help="table order: highest score (default), alphabetical name, most failures, or slowest average duration",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="show plain-text explanation of inputs and score calculation for flagged flaky tests",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable ANSI color formatting in terminal output",
    )
    args = parser.parse_args(argv)
    if args.output is not None and (args.html is not None or args.ctrf):
        parser.error("--output cannot be combined with --html or --ctrf")
    if not 0 <= args.min_score <= 1:
        parser.error("--min-score must be between 0 and 1")
    if args.min_fails is not None and args.min_fails < 1:
        parser.error("--min-fails must be 1 or greater")
    if args.top is not None and args.top < 1:
        parser.error("--top must be 1 or greater")
    if args.max_flaky is not None and args.max_flaky < 0:
        parser.error("--max-flaky must be 0 or greater")
    if args.min_runs < 1:
        parser.error("--min-runs must be 1 or greater")

    if args.reports.count("-") > 1:
        parser.error("standard input (-) can only be read once")

    reports = []
    for argument in args.reports:
        if argument == "-":
            reports.append(argument)
            continue
        directory = Path(argument)
        if directory.is_dir():
            files = sorted(path for path in directory.glob("*.xml") if path.is_file())
            # Allure writes one file per test, so a results directory is one run.
            if any(p.is_file() for p in directory.glob("*-result.json")):
                # XML attachments and environment metadata are not test reports.
                files = [
                    p for p in files if p.name != "environment.xml" and not p.name.endswith("-attachment.xml")
                ]
                files.append(directory)
            if not files:
                parser.error(f"No XML reports found in {directory} and no Allure *-result.json files")
            reports.extend(str(path) for path in files)
        else:
            reports.append(argument)

    results = []
    last_run = []
    skipped_in_all: set[str] | None = None
    for path in reports:
        try:
            if path == "-":
                # Detection and parsing both open the report. Give them a
                # reusable file without keeping the whole stream in memory.
                with TemporaryDirectory() as folder:
                    report_path = Path(folder) / "stdin.xml"
                    with report_path.open("wb") as target:
                        copyfileobj(sys.stdin.buffer, target)
                    last_run = parse_report(str(report_path))
            else:
                last_run = parse_report(path)
        except FileNotFoundError:
            print(f"error: report file not found: {path}", file=sys.stderr)
            return 2
        except IsADirectoryError:
            print(f"error: report path is a directory, not a file: {path}", file=sys.stderr)
            return 2
        except AllureParseError as exc:
            print(f"error: could not parse Allure result {exc}", file=sys.stderr)
            return 2
        except ET.ParseError as exc:
            print(f"error: could not parse XML report {path}: {exc}", file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"error: could not read report {path}: {exc.strerror or exc}", file=sys.stderr)
            return 2
        results.extend(last_run)
        skipped = {result.name for result in last_run if result.status == "skipped"}
        if skipped_in_all is None:
            skipped_in_all = skipped
        else:
            skipped_in_all.intersection_update(skipped)

    if args.include or args.exclude:
        results = [
            result for result in results
            if (not args.include or args.include.search(result.name))
            and (not args.exclude or not args.exclude.search(result.name))
        ]

    report = analyze(results, min_runs=args.min_runs)
    always_skipped = sorted(
        row["name"] for row in report
        if skipped_in_all and row["name"] in skipped_in_all and row["runs"] == 0
    )
    for name in always_skipped:
        print(f"warning: {name!r} was skipped in all {len(reports)} reports", file=sys.stderr)
    matching = [
        r
        for r in report
        if r["flake_score"] >= args.min_score
        and (args.min_fails is None or r["fails"] >= args.min_fails)
    ]
    flaky = [r for r in matching if r["flaky"]]

    no_color = args.no_color or bool(os.getenv("NO_COLOR"))
    report_buffer = StringIO(newline="") if args.output is not None else None
    stream = report_buffer if report_buffer is not None else sys.stdout
    use_color = not no_color and stream.isatty()

    if args.csv:
        writer = csv.writer(stream, lineterminator="\n")
        fields = ("flake_score", "passes", "fails", "skips", "runs")
        writer.writerow((*fields, "test"))
        for row in flaky:
            writer.writerow([row[field] for field in fields] + [row["name"]])
    elif args.markdown:
        print(render_markdown(flaky), file=stream)
    elif args.json:
        if args.explain:
            for r in matching:
                p = r["passes"] / r["runs"] if r["runs"] > 0 else 0.0
                r["explanation"] = {
                    "passes": r["passes"],
                    "fails": r["fails"],
                    "runs": r["runs"],
                    "pass_rate": round(p, 4),
                    "inputs": f"passes={r['passes']}, fails={r['fails']}, runs={r['runs']}",
                    "flake_score": r["flake_score"],
                    "reason": (
                        f"Flagged flaky because test has both passes ({r['passes']}) "
                        f"and fails ({r['fails']}) across {r['runs']} runs"
                        if r["flaky"]
                        else "Not flagged as flaky"
                    ),
                }
        print(json.dumps({"flaky": flaky, "all": matching}, indent=2), file=stream)
    elif args.ctrf:
        print(render_ctrf(last_run, matching, len(reports), package_version))
    elif args.html is not None:
        try:
            args.html.write_text(render_report(flaky, len(reports)), encoding="utf-8")
        except OSError as exc:
            print(f"error: could not write HTML report {args.html}: {exc.strerror or exc}", file=sys.stderr)
            return 2
    else:
        table_rows = matching if args.show_all else flaky
        shown = table_rows if args.top is None else table_rows[: args.top]
        if not table_rows:
            print(f"No flaky tests found across {len(reports)} report(s).", file=stream)
        else:
            header = f"{'FLAKE':<7}{'PASS':<6}{'FAIL':<6}{'AVG':<9}TEST"
            print(colorize(header, "1", use_color), file=stream)
            if args.sort == "name":
                shown.sort(key=lambda row: row["name"])
            elif args.sort == "fails":
                shown.sort(key=lambda row: row["fails"], reverse=True)
            elif args.sort == "duration":
                shown.sort(key=lambda row: row["avg_duration"], reverse=True)
            for r in shown:
                duration = f"{r['avg_duration']:.2f}s"
                score_str = f"{r['flake_score']:<7}"
                colored_score = colorize(score_str, "31" if r["flaky"] else "32", use_color)
                print(f"{colored_score}{r['passes']:<6}{r['fails']:<6}{duration:<9}{r['name']}", file=stream)
                if args.explain:
                    print(explain_flaky_test(r, len(reports)), file=stream)
            if len(shown) < len(table_rows):
                print(
                    f"\nShowing top {len(shown)} of {len(table_rows)} "
                    f"{'tracked' if args.show_all else 'flaky'} test(s) "
                    f"out of {len(report)} tracked.", file=stream
                )
            else:
                print(f"\n{len(flaky)} flaky test(s) out of {len(report)} tracked.", file=stream)

    if report_buffer is not None:
        try:
            args.output.write_text(report_buffer.getvalue(), encoding="utf-8", newline="")
        except OSError as exc:
            print(f"error: could not write report {args.output}: {exc.strerror or exc}", file=sys.stderr)
            return 2
        print(f"Wrote report to {args.output}", file=sys.stderr)

    if args.fail_on_flaky and flaky:
        return 1
    if args.max_flaky is not None and len(flaky) > args.max_flaky:
        print(
            f"error: {len(flaky)} flaky test(s) exceed --max-flaky budget of {args.max_flaky}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
