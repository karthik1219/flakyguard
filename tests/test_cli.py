import csv
import io
import json

import pytest

from flakyguard.cli import main
from flakyguard.core import TestResult

RUNS = [
    # run 1: coin fails, mostly passes
    """<?xml version="1.0"?>
<testsuite name="suite">
  <testcase classname="S" name="coin"><failure message="boom"/></testcase>
  <testcase classname="S" name="mostly"/>
  <testcase classname="S" name="stable"/>
</testsuite>
""",
    # run 2: coin passes, mostly passes
    """<?xml version="1.0"?>
<testsuite name="suite">
  <testcase classname="S" name="coin"/>
  <testcase classname="S" name="mostly"/>
  <testcase classname="S" name="stable"/>
</testsuite>
""",
    # run 3: coin fails, mostly passes
    """<?xml version="1.0"?>
<testsuite name="suite">
  <testcase classname="S" name="coin"><failure message="boom"/></testcase>
  <testcase classname="S" name="mostly"/>
  <testcase classname="S" name="stable"/>
</testsuite>
""",
    # run 4: coin passes, mostly fails
    """<?xml version="1.0"?>
<testsuite name="suite">
  <testcase classname="S" name="coin"/>
  <testcase classname="S" name="mostly"><failure message="boom"/></testcase>
  <testcase classname="S" name="stable"/>
</testsuite>
""",
]


def write_reports(tmp_path):
    paths = []
    for i, body in enumerate(RUNS):
        p = tmp_path / f"run{i}.xml"
        p.write_text(body)
        paths.append(str(p))
    return paths


def test_warns_only_when_a_test_is_skipped_in_every_report(tmp_path, capsys):
    always = '<testcase name="always"><skipped/></testcase>'
    sometimes = '<testcase name="sometimes"><skipped/></testcase>'
    missing = '<testcase name="missing"><skipped/></testcase>'
    first = tmp_path / "first.xml"
    second = tmp_path / "second.xml"
    first.write_text(f"<testsuite>{always}{sometimes}{missing}{missing}</testsuite>")
    second.write_text(f'<testsuite>{always}<testcase name="sometimes"/></testsuite>')

    assert main([str(first), str(second), "--json", "--fail-on-flaky"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["flaky"] == []
    assert "always" in captured.err
    assert "skipped in all 2 reports" in captured.err
    assert "sometimes" not in captured.err
    assert "missing" not in captured.err

    assert main([str(first), str(second), "--exclude", "^always$"]) == 0
    assert capsys.readouterr().err == ""


def test_table_shows_average_seconds_without_changing_json(monkeypatch, capsys):
    records = [TestResult("slow", "failed", 1.234)] + [TestResult("slow", "passed", 1.234)] * 2
    monkeypatch.setattr("flakyguard.cli.parse_report", lambda path: records)
    assert main(["report.xml"]) == 0
    header, row = capsys.readouterr().out.splitlines()[:2]
    assert header.index("AVG") == row.index("1.23s")
    assert header.index("TEST") == row.index("slow")
    assert main(["report.xml", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["flaky"][0]["avg_duration"] == 1.234
def test_version_uses_package_metadata_without_reports(monkeypatch, capsys):
    monkeypatch.setattr("flakyguard.cli.version", lambda name: "2.3.4")
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out == "flakyguard 2.3.4\n"


def test_top_limits_table_rows(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main([*paths, "--top", "1"]) == 0
    out = capsys.readouterr().out
    assert "S::coin" in out
    assert "S::mostly" not in out
    assert "Showing top 1 of 2 flaky test(s) out of 3 tracked." in out


def test_default_shows_all_flaky_tests(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main(paths) == 0
    out = capsys.readouterr().out
    assert "S::coin" in out and "S::mostly" in out
    assert "2 flaky test(s) out of 3 tracked." in out


@pytest.mark.parametrize(
    ("threshold", "expected"),
    [
        ("0", ["S::coin", "S::mostly"]),
        ("0.5", ["S::coin", "S::mostly"]),
        ("0.8113", ["S::coin", "S::mostly"]),
        ("0.8114", ["S::coin"]),
        ("1", ["S::coin"]),
    ],
)
def test_min_score_filters_both_json_lists(tmp_path, capsys, threshold, expected):
    paths = write_reports(tmp_path)
    assert main([*paths, "--json"]) == 0
    baseline = json.loads(capsys.readouterr().out)

    assert main([*paths, "--json", "--min-score", threshold]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["name"] for row in payload["flaky"]] == expected
    assert payload["all"] == [
        row for row in baseline["all"] if row["flake_score"] >= float(threshold)
    ]


def test_min_score_filters_table_and_csv(tmp_path, capsys):
    paths = write_reports(tmp_path)
    args = [*paths, "--min-score", "0.9", "--top", "1", "--fail-on-flaky"]

    assert main(args) == 1
    out = capsys.readouterr().out
    assert "S::coin" in out and "S::mostly" not in out
    assert "1 flaky test(s) out of 3 tracked." in out

    assert main([*args, "--csv"]) == 1
    rows = list(csv.reader(capsys.readouterr().out.splitlines()))
    assert [row[-1] for row in rows] == ["test", "S::coin"]


def test_min_score_excludes_below_threshold_from_ci_gate(tmp_path, capsys):
    paths = write_reports(tmp_path)[1:]
    assert main([*paths, "--fail-on-flaky"]) == 1
    capsys.readouterr()

    assert main([*paths, "--fail-on-flaky", "--min-score", "1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["flaky"] == []
    assert payload["all"] == []


@pytest.mark.parametrize("value", ["-0.1", "1.1", "nan", "inf", "-inf", "not-a-score"])
def test_min_score_rejects_invalid_values(capsys, value):
    with pytest.raises(SystemExit) as excinfo:
        main(["report.xml", f"--min-score={value}"])
    assert excinfo.value.code == 2
    error = capsys.readouterr().err
    assert "error:" in error and "--min-score" in error
    if value != "not-a-score":
        assert "between 0 and 1" in error


def test_top_keeps_full_json_output(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main([*paths, "--top", "1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in payload["flaky"]] == ["S::coin", "S::mostly"]
    assert len(payload["all"]) == 3


def test_top_zero_is_rejected(tmp_path, capsys):
    paths = write_reports(tmp_path)
    with pytest.raises(SystemExit) as excinfo:
        main([*paths, "--top", "0"])
    assert excinfo.value.code == 2
    assert "--top must be 1 or greater" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ([], ["beta", "gamma", "alpha"]),
        (["--sort", "score"], ["beta", "gamma", "alpha"]),
        (["--sort", "name"], ["alpha", "beta", "gamma"]),
        (["--sort", "fails"], ["gamma", "beta", "alpha"]),
    ],
)
def test_table_order(options, expected, monkeypatch, capsys):
    records = [
        TestResult(name, "failed" if i < fails else "passed")
        for name, fails in [("alpha", 1), ("beta", 2), ("gamma", 3)]
        for i in range(4)
    ]
    monkeypatch.setattr("flakyguard.cli.parse_report", lambda path: records)
    assert main(["report.xml", "--fail-on-flaky", *options]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[-1] for line in lines[1:4]] == expected

    assert main(["report.xml", "--json", *options]) == 0
    result = json.loads(capsys.readouterr().out)
    assert [row["name"] for row in result["flaky"]] == ["beta", "gamma", "alpha"]


def test_top_selects_by_score_before_sorting(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main([*paths, "--top", "1", "--sort", "fails", "--fail-on-flaky"]) == 1
    out = capsys.readouterr().out
    assert "S::coin" in out and "S::mostly" not in out
    assert main([*paths, "--top", "1", "--sort", "fails", "--json"]) == 0
    assert [r["name"] for r in json.loads(capsys.readouterr().out)["flaky"]] == [
        "S::coin", "S::mostly"
    ]


def test_equal_failure_counts_keep_score_order(monkeypatch, capsys):
    records = [
        TestResult(name, "failed" if i == 0 else "passed")
        for name, runs in [("alpha", 5), ("beta", 3)]
        for i in range(runs)
    ]
    monkeypatch.setattr("flakyguard.cli.parse_report", lambda path: records)
    assert main(["report.xml", "--sort", "fails"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[-1] for line in lines[1:3]] == ["beta", "alpha"]


def test_sort_duration_orders_slowest_first_and_ties_by_score(monkeypatch, capsys):
    records = [
        # beta: score 1.0 (2 fails / 4 runs), avg_duration 1.5s
        *[TestResult("beta", "failed" if i < 2 else "passed", 1.5) for i in range(4)],
        # alpha: score ~0.9183 (2 fails / 3 runs), avg_duration 3.0s
        *[TestResult("alpha", "failed" if i < 2 else "passed", 3.0) for i in range(3)],
        # gamma: score ~0.8113 (1 fail / 4 runs), avg_duration 1.5s
        *[TestResult("gamma", "failed" if i == 0 else "passed", 1.5) for i in range(4)],
    ]
    monkeypatch.setattr("flakyguard.cli.parse_report", lambda path: records)

    assert main(["report.xml", "--sort", "duration"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[-1] for line in lines[1:4]] == ["alpha", "beta", "gamma"]

    assert main(["report.xml", "--top", "2", "--sort", "duration"]) == 0
    top_lines = capsys.readouterr().out.splitlines()
    # --top 2 selects the two highest flake scores (beta=1.0, alpha=0.9183) before sorting by duration
    assert [line.split()[-1] for line in top_lines[1:3]] == ["alpha", "beta"]

    assert main(["report.xml", "--sort", "duration", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["name"] for row in payload["flaky"]] == ["beta", "alpha", "gamma"]


def test_directory_reads_only_immediate_xml_files(tmp_path, capsys):
    paths = write_reports(tmp_path)
    (tmp_path / "ignored.txt").write_text("not XML")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "bad.xml").write_text("not XML")
    (tmp_path / "folder.xml").mkdir()
    assert main([*paths, "--json"]) == 0
    expected = json.loads(capsys.readouterr().out)
    assert main([str(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == expected


def test_directory_and_explicit_file_count_individual_reports(tmp_path, capsys):
    folder = tmp_path / "reports"
    folder.mkdir()
    write_reports(folder)
    extra = tmp_path / "extra.xml"
    extra.write_text(RUNS[0])
    assert main([str(folder), str(extra), "--min-runs", "6"]) == 0
    assert "across 5 report(s)" in capsys.readouterr().out


def test_directory_without_xml_is_a_usage_error(tmp_path, capsys):
    (tmp_path / "notes.txt").touch()
    with pytest.raises(SystemExit) as exc:
        main([str(tmp_path)])
    assert exc.value.code == 2
    assert f"No XML reports found in {tmp_path}" in capsys.readouterr().err
def test_csv_preserves_score_order_and_exit_code(tmp_path, capsys):
    paths = write_reports(tmp_path)
    for path in tmp_path.glob("*.xml"):
        path.write_text(path.read_text().replace("coin", "coin,flip"))
    assert main([*paths, "--csv", "--fail-on-flaky", "--top", "1"]) == 1
    rows = list(csv.reader(capsys.readouterr().out.splitlines()))
    assert rows[0] == ["flake_score", "passes", "fails", "skips", "runs", "test"]
    assert rows[1] == ["1.0", "2", "2", "0", "4", "S::coin,flip"]
    assert [row[-1] for row in rows[1:]] == ["S::coin,flip", "S::mostly"]


def test_csv_empty_report_has_only_header(tmp_path, capsys):
    assert main([write_reports(tmp_path)[0], "--csv"]) == 0
    assert capsys.readouterr().out.splitlines() == ["flake_score,passes,fails,skips,runs,test"]


def test_csv_conflicts_with_json():
    with pytest.raises(SystemExit) as exc:
        main(["report.xml", "--json", "--csv"])
    assert exc.value.code == 2
def test_stdin_mixes_with_files(tmp_path, monkeypatch, capsys):
    paths = write_reports(tmp_path)
    assert main([*paths, "--json"]) == 0
    expected = json.loads(capsys.readouterr().out)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(RUNS[0].encode())))
    assert main(["-", *paths[1:], "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == expected


def test_stdin_preserves_report_encoding(monkeypatch, capsys):
    report = (
        '<?xml version="1.0" encoding="ISO-8859-1"?>'
        '<testng-results><test-method name="café" status="PASS"/></testng-results>'
    )
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(report.encode("latin-1"))))
    assert main(["-", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["all"][0]["name"] == "café"


def test_stdin_malformed_report(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"<broken>")))
    assert main(["-"]) == 2
    assert "could not parse XML report -" in capsys.readouterr().err


def test_repeated_stdin_is_rejected(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["-", "-"])
    assert exc.value.code == 2
    assert "standard input (-) can only be read once" in capsys.readouterr().err


def test_missing_report_file_is_a_friendly_error(tmp_path, capsys):
    missing = tmp_path / "nope.xml"
    assert main([str(missing)]) == 2
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert str(missing) in captured.err


def test_directory_as_report_is_a_friendly_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc: main([str(tmp_path)])
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert str(tmp_path) in captured.err and exc.value.code == 2


def test_malformed_xml_report_is_a_friendly_error(tmp_path, capsys):
    bad = tmp_path / "bad.xml"
    bad.write_text("this is not xml")
    assert main([str(bad)]) == 2
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert str(bad) in captured.err


def test_markdown_table_escapes_pipes_in_test_names(tmp_path, capsys):
    paths = write_reports(tmp_path)
    for path in tmp_path.glob("*.xml"):
        path.write_text(path.read_text().replace("coin", "coin|flip"))
    assert main([*paths, "--markdown", "--fail-on-flaky"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "| Score | Pass | Fail | Avg duration | Test |"
    assert lines[1] == "| ---: | ---: | ---: | ---: | --- |"
    assert lines[2] == "| 1.0 | 2 | 2 | 0.00s | S::coin\\|flip |"
    assert lines[3].endswith("| S::mostly |")
    assert len(lines) == 4


def test_markdown_empty_report_has_header_and_separator(tmp_path, capsys):
    assert main([write_reports(tmp_path)[0], "--markdown"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "| Score | Pass | Fail | Avg duration | Test |",
        "| ---: | ---: | ---: | ---: | --- |",
    ]


def test_markdown_conflicts_with_json_and_csv():
    for other in ("--json", "--csv"):
        with pytest.raises(SystemExit) as exc:
            main(["report.xml", "--markdown", other])
        assert exc.value.code == 2


@pytest.mark.parametrize("value", ["0", "-1", "-5"])
def test_min_fails_rejects_values_below_one(capsys, value):
    with pytest.raises(SystemExit) as exc:
        main(["report.xml", "--min-fails", value])
    assert exc.value.code == 2
    assert "--min-fails must be 1 or greater" in capsys.readouterr().err


def test_min_fails_filters_table_json_csv_and_composes_with_min_score(tmp_path, capsys):
    paths = write_reports(tmp_path)

    # Boundary: --min-fails 1 keeps both S::coin (2 fails) and S::mostly (1 fail), drops S::stable (0)
    assert main([*paths, "--min-fails", "1", "--json"]) == 0
    payload1 = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in payload1["flaky"]] == ["S::coin", "S::mostly"]
    assert [r["name"] for r in payload1["all"]] == ["S::coin", "S::mostly"]

    # Boundary: --min-fails 2 keeps only S::coin across table, JSON, and CSV
    assert main([*paths, "--min-fails", "2", "--fail-on-flaky"]) == 1
    table_out = capsys.readouterr().out
    assert "S::coin" in table_out and "S::mostly" not in table_out
    assert "1 flaky test(s) out of 3 tracked." in table_out

    assert main([*paths, "--min-fails", "2", "--json"]) == 0
    payload2 = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in payload2["flaky"]] == ["S::coin"]
    assert [r["name"] for r in payload2["all"]] == ["S::coin"]

    assert main([*paths, "--min-fails", "2", "--csv"]) == 0
    csv_rows = list(csv.reader(capsys.readouterr().out.splitlines()))
    assert [row[-1] for row in csv_rows] == ["test", "S::coin"]

    # Boundary: --min-fails 3 excludes all tests and clears --fail-on-flaky
    assert main([*paths, "--min-fails", "3", "--fail-on-flaky"]) == 0
    assert "No flaky tests found across 4 report(s)." in capsys.readouterr().out


def test_min_fails_composes_with_min_score(monkeypatch, capsys):
    records = [
        # alpha: 1 fail / 4 runs (score ~0.8113)
        *[TestResult("alpha", "failed" if i == 0 else "passed") for i in range(4)],
        # beta: 2 fails / 4 runs (score 1.0)
        *[TestResult("beta", "failed" if i < 2 else "passed") for i in range(4)],
        # gamma: 3 fails / 4 runs (score ~0.8113)
        *[TestResult("gamma", "failed" if i < 3 else "passed") for i in range(4)],
    ]
    monkeypatch.setattr("flakyguard.cli.parse_report", lambda path: records)

    assert main(["report.xml", "--min-fails", "2", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in payload["flaky"]] == ["beta", "gamma"]

    assert main(["report.xml", "--min-fails", "2", "--min-score", "0.9", "--json"]) == 0
    composed = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in composed["flaky"]] == ["beta"]


def test_max_flaky_budget_gate(tmp_path, capsys):
    paths = write_reports(tmp_path)
    # Two flaky tests in the fixture: budget 2 passes, budget 1 fails.
    assert main([*paths, "--max-flaky", "2"]) == 0
    capsys.readouterr()
    assert main([*paths, "--max-flaky", "1"]) == 1


def test_max_flaky_rejects_negative(tmp_path):
    paths = write_reports(tmp_path)
    with pytest.raises(SystemExit):
        main([*paths, "--max-flaky", "-1"])


def test_show_all_lists_stable_tests(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main([*paths, "--show-all"]) == 0
    out = capsys.readouterr().out
    assert "S::stable" in out
    assert "2 flaky test(s) out of 3 tracked." in out


def test_table_hides_stable_tests_by_default(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main(paths) == 0
    assert "S::stable" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("filters", "names"),
    [
        (["--include", "coin$"], {"S::coin"}),
        (["--exclude", "coin$"], {"S::mostly", "S::stable"}),
        (["--include", "^S::", "--exclude", "mostly"], {"S::coin", "S::stable"}),
        (["--include", "missing"], set()),
        (["--exclude", "missing"], {"S::coin", "S::mostly", "S::stable"}),
    ],
)
def test_name_filters_select_tracked_tests(tmp_path, capsys, filters, names):
    paths = write_reports(tmp_path)
    assert main([*paths, "--json", *filters]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {row["name"] for row in data["all"]} == names
    assert {row["name"] for row in data["flaky"]} == names - {"S::stable"}


def test_exclusion_takes_precedence_for_ci_gate(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main([*paths, "--include", "coin", "--exclude", "coin", "--fail-on-flaky"]) == 0
    assert "S::coin" not in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--include", "--exclude"])
def test_name_filter_reports_invalid_pattern(flag, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["report.xml", flag, "["])
    assert exc.value.code == 2
    assert f"{flag}: invalid regular expression" in capsys.readouterr().err
def test_ctrf_exports_last_run_with_cross_run_history(tmp_path, capsys):
    paths = write_reports(tmp_path)
    final = tmp_path / "run3.xml"
    final.write_text(
        final.read_text()
        .replace('name="coin"/>', 'name="coin" time="0.25"/>')
        .replace('name="stable"/>', 'name="stable"><skipped/></testcase>')
    )
    assert main([*paths, "--ctrf", "--min-score", "0.9", "--fail-on-flaky"]) == 1
    output = capsys.readouterr()
    assert not output.err
    payload = json.loads(output.out)
    assert payload["reportFormat"] == "CTRF"
    assert payload["specVersion"] == "0.3.0"
    results = payload["results"]
    assert results["tool"]["name"] == "flakyguard"
    assert results["summary"] == {
        "tests": 3, "passed": 1, "failed": 1, "skipped": 1,
        "pending": 0, "other": 0, "start": 0, "stop": 0,
    }
    assert results["tests"] == [
        {"name": "S::coin", "status": "passed", "duration": 250},
        {"name": "S::mostly", "status": "failed", "duration": 0},
        {"name": "S::stable", "status": "skipped", "duration": 0},
    ]
    history = results["extra"]["flakyguard.history"]
    assert history == {
        "reportCount": 4,
        "tests": [{
            "name": "S::coin", "runs": 4, "passes": 2, "fails": 2, "skips": 0,
            "flake_score": 1.0, "flaky": True,
        }],
    }


def test_ctrf_empty_report(tmp_path, capsys):
    report = tmp_path / "empty.xml"
    report.write_text("<testsuite/>")
    assert main([str(report), "--ctrf"]) == 0
    results = json.loads(capsys.readouterr().out)["results"]
    assert results["summary"]["tests"] == 0
    assert results["tests"] == []
    assert results["extra"]["flakyguard.history"] == {"reportCount": 1, "tests": []}


def test_ctrf_conflicts_with_json(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["report.xml", "--json", "--ctrf"])
    assert exc.value.code == 2
    assert "not allowed with argument --json" in capsys.readouterr().err


def test_explain_flag_table_and_json_output(tmp_path, capsys):
    r1 = tmp_path / "r1.xml"
    r2 = tmp_path / "r2.xml"
    r3 = tmp_path / "r3.xml"

    r1.write_text('<testsuite><testcase name="testA" time="0.1"><failure/></testcase></testsuite>')
    r2.write_text('<testsuite><testcase name="testA" time="0.1"/></testsuite>')
    r3.write_text('<testsuite><testcase name="testA" time="0.1"/></testsuite>')

    # Table output with --explain
    assert main([str(r1), str(r2), str(r3), "--explain", "--no-color"]) == 0
    out = capsys.readouterr().out
    assert "Explanation for testA:" in out
    assert "Pass count: 2 | Fail count: 1 | Total runs seen: 3" in out
    assert "Score calculation inputs:" in out
    assert "Flaky score formula:" in out

    # JSON output with --explain
    assert main([str(r1), str(r2), str(r3), "--json", "--explain"]) == 0
    json_out = json.loads(capsys.readouterr().out)
    assert len(json_out["flaky"]) == 1
    exp = json_out["flaky"][0]["explanation"]
    assert exp["passes"] == 2
    assert exp["fails"] == 1
    assert exp["runs"] == 3


def test_no_color_flag_and_env_var(tmp_path, capsys, monkeypatch):
    r1 = tmp_path / "r1.xml"
    r2 = tmp_path / "r2.xml"
    r3 = tmp_path / "r3.xml"

    r1.write_text('<testsuite><testcase name="testA" time="0.1"><failure/></testcase></testsuite>')
    r2.write_text('<testsuite><testcase name="testA" time="0.1"/></testsuite>')
    r3.write_text('<testsuite><testcase name="testA" time="0.1"/></testsuite>')

    # --no-color flag
    assert main([str(r1), str(r2), str(r3), "--no-color"]) == 0
    out_flag = capsys.readouterr().out
    assert "\033[" not in out_flag

    # NO_COLOR environment variable
    monkeypatch.setenv("NO_COLOR", "1")
    assert main([str(r1), str(r2), str(r3)]) == 0
    out_env = capsys.readouterr().out
    assert "\033[" not in out_env


@pytest.mark.parametrize("flags", [[], ["--json"], ["--csv"], ["--markdown"], ["--show-all", "--top", "1", "--explain"], ["--json", "--explain"]])
def test_output_file_matches_standard_output(tmp_path, capsys, flags):
    paths = write_reports(tmp_path)
    target = tmp_path / "report"
    assert main([*paths, *flags]) == 0
    expected = capsys.readouterr().out
    assert expected
    assert main([*paths, *flags, "--output", str(target)]) == 0
    assert target.read_bytes() == expected.encode("utf-8")
    assert capsys.readouterr() == ("", f"Wrote report to {target}\n")


def test_output_file_preserves_gate_status(tmp_path, capsys):
    paths = write_reports(tmp_path)
    target = tmp_path / "report.json"
    assert main([*paths, "--json", "--output", str(target), "--fail-on-flaky"]) == 1
    assert json.loads(target.read_text(encoding="utf-8"))["flaky"]
    assert capsys.readouterr() == ("", f"Wrote report to {target}\n")


def test_output_file_reports_write_failure(tmp_path, capsys):
    paths = write_reports(tmp_path)
    assert main([*paths, "--csv", "--output", str(tmp_path)]) == 2
    result = capsys.readouterr()
    assert result.out == ""
    assert "could not write report" in result.err
    assert "Traceback" not in result.err
