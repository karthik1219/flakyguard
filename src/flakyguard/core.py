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


def parse_junit_xml(path: str) -> list[TestResult]:
    """Parse a JUnit XML report (Surefire, pytest, Jest, Go, ...)."""
    results: list[TestResult] = []
    for case in ET.parse(path).getroot().iter():
        if _local(case.tag) != "testcase":
            continue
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
    return results


def parse_testng_xml(path: str) -> list[TestResult]:
    """Parse a TestNG testng-results.xml report."""
    results: list[TestResult] = []
    classname = ""
    for event, method in ET.iterparse(path, events=("start", "end")):
        tag = _local(method.tag)
        if tag == "class":
            classname = method.get("name", "") if event == "start" else ""
        if event != "start" or tag != "test-method":
            continue
        if method.get("is-config") == "true":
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
    return results


def parse_report(path: str) -> list[TestResult]:
    """Auto-detect JUnit vs TestNG by root element."""
    root = ET.parse(path).getroot()
    if _local(root.tag) == "testng-results":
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
