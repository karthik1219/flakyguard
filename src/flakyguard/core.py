from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class TestResult:
    __test__ = False
    name: str
    status: str  # passed | failed | skipped
    duration: float = 0.0


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _iter_elements(path: str, target_tag: str):
    """Yield (elem, parent) for finished elements matching ``target_tag`` in streaming order."""
    stack: list[ET.Element] = []
    with open(path, "rb") as fh:
        for event, elem in ET.iterparse(fh, events=("start", "end")):
            if event == "start":
                stack.append(elem)
                continue
            stack.pop()
            if _local(elem.tag) == target_tag:
                parent = stack[-1] if stack else None
                yield elem, parent


def parse_junit_xml(path: str) -> list[TestResult]:
    """Parse a JUnit XML report (Surefire, pytest, Jest, Go, ...)."""
    results: list[TestResult] = []
    for case, parent in _iter_elements(path, "testcase"):
        name = case.get("name", "unknown")
        classname = case.get("classname", "")
        full = f"{classname}::{name}" if classname else name
        status = "passed"
        for child in case:
            tag = _local(child.tag)
            if tag in ("failure", "error"):
                status = "failed"
            elif tag == "skipped":
                status = "skipped"
        try:
            duration = float(case.get("time", 0) or 0)
        except ValueError:
            duration = 0.0
        results.append(TestResult(full, status, duration))
        case.clear()
        if parent is not None:
            parent.remove(case)
    return results


def parse_testng_xml(path: str) -> list[TestResult]:
    """Parse a TestNG testng-results.xml report."""
    results: list[TestResult] = []
    classname = ""
    parent = None
    for event, method in ET.iterparse(path, events=("start", "end")):
        tag = _local(method.tag)
        if tag == "class":
            classname = method.get("name", "") if event == "start" else ""
        if event != "start" or tag != "test-method":
            continue
        if method.get("is-config") == "true":
            method.clear()
            if parent is not None:
                parent.remove(method)
            continue
        name = method.get("name", "unknown")
        if classname:
            name = f"{classname}::{name}"
        outcome = (method.get("status") or "").upper()
        # TestNG reports unsuccessful attempts that will be retried as SKIP.
        if outcome == "SKIP" and method.get("retried") == "true":
            outcome = "FAIL"
        status = {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}.get(outcome, "skipped")
        try:
            duration = float(method.get("duration-ms", 0) or 0) / 1000.0
        except ValueError:
            duration = 0.0
        results.append(TestResult(name, status, duration))
        method.clear()
        if parent is not None:
            parent.remove(method)
    return results


def parse_report(path: str) -> list[TestResult]:
    """Auto-detect JUnit vs TestNG by root element."""
    root_tag = ""
    with open(path, "rb") as fh:
        for _, elem in ET.iterparse(fh, events=("start",)):
            root_tag = _local(elem.tag)
            break
    if root_tag == "testng-results":
        return parse_testng_xml(path)
    return parse_junit_xml(path)


def flake_score(passes: int, fails: int) -> float:
    """0 = stable, 1 = coin flip. Entropy of the pass/fail split."""
    total = passes + fails
    if total == 0 or passes == 0 or fails == 0:
        return 0.0
    p = passes / total
    return -(p * math.log2(p) + (1 - p) * math.log2(1 - p))


def analyze(results: list[TestResult], min_runs: int = 3) -> list[dict]:
    """Rank tests by flakiness across repeated runs.

    A test is flaky only if it both passed and failed across runs.
    Returns dicts sorted by flake score, worst first.
    """
    by_name: dict[str, list[TestResult]] = defaultdict(list)
    for r in results:
        by_name[r.name].append(r)

    report = []
    for name, runs in by_name.items():
        passes = sum(r.status == "passed" for r in runs)
        fails = sum(r.status == "failed" for r in runs)
        skips = sum(r.status == "skipped" for r in runs)
        total = passes + fails
        report.append(
            {
                "name": name,
                "runs": total,
                "passes": passes,
                "fails": fails,
                "skips": skips,
                "flake_score": round(flake_score(passes, fails), 4),
                "flaky": passes > 0 and fails > 0 and total >= min_runs,
                "avg_duration": round(
                    sum(r.duration for r in runs) / len(runs), 3
                ) if runs else 0.0,
            }
        )
    return sorted(report, key=lambda d: (-d["flake_score"], -d["fails"], d["name"]))


def explain_flaky_test(row: dict, total_reports: int = 0) -> str:
    """Return a plain wording explanation of why a test was flagged flaky and its score calculation inputs."""
    passes = row["passes"]
    fails = row["fails"]
    runs = row["runs"]
    score = row["flake_score"]
    p = passes / runs if runs > 0 else 0.0

    reports_info = f" across {total_reports} report(s)" if total_reports > 0 else ""
    lines = [
        f"  Explanation for {row['name']}:",
        f"    • Pass count: {passes} | Fail count: {fails} | Total runs seen: {runs}{reports_info}",
        f"    • Score calculation inputs: pass_rate (p) = {passes}/{runs} = {p:.4f}",
        f"    • Flaky score formula: Shannon entropy -(p * log2(p) + (1 - p) * log2(1 - p)) = {score:.4f}",
    ]
    if row.get("flaky"):
        lines.append(
            f"    • Reason: Flagged flaky because test has both passes ({passes}) and fails ({fails}) across {runs} runs."
        )
    else:
        lines.append("    • Reason: Not flagged as flaky.")
    return "\n".join(lines)
