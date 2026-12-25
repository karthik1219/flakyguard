import json

from flakyguard.cli import main
from flakyguard.core import parse_report, report_durations


def reports(tmp_path, rows):
    paths = []
    for index, sample in enumerate(rows):
        path = tmp_path / f"run-{index}.xml"
        cases = []
        for name, duration in sample.items():
            cases.append(f'<testcase name="{name}" time="{duration}"/>')
        path.write_text("<testsuite>" + "".join(cases) + "</testsuite>")
        paths.append(str(path))
    return paths


def test_stable_slowdown_reported_independently_of_flaky_gate(tmp_path, capsys):
    paths = reports(tmp_path, [
        {"slowing": 1, "stable": 1, "boundary": 1, "decimal_boundary": 0.30, "fast": 0.001},
        {"slowing": 1, "stable": 1, "boundary": 1, "decimal_boundary": 0.30, "fast": 0.002},
        {"slowing": 2, "stable": 1, "boundary": 1.5, "decimal_boundary": 0.45, "fast": 0.005},
        {"slowing": 2, "stable": 1, "boundary": 1.5, "decimal_boundary": 0.45, "fast": 0.006},
    ])
    assert main([*paths, "--fail-on-flaky"]) == 0
    printed = capsys.readouterr().out
    assert "Duration regressions" in printed
    assert "slowing" in printed
    assert "1.00s" in printed and "2.00s" in printed
    assert all(name not in printed for name in ["stable", "boundary", "decimal_boundary", "fast"])

    assert main([*paths, "--json", "--fail-on-flaky"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["flaky"] == []
    by_name = {row["name"]: row for row in payload["all"]}
    assert by_name["slowing"]["duration_regression"] == {
        "baseline_median": 1.0,
        "recent_median": 2.0,
    }
    assert all("duration_regression" not in by_name[name]
               for name in ["stable", "boundary", "decimal_boundary", "fast"])


def test_median_resists_one_spike_and_requires_two_samples_per_half(tmp_path, capsys):
    paths = reports(tmp_path, [
        {"spike": 1, "sustained": 1, "too_few": 1, "missing": 0},
        {"spike": 1, "sustained": 1, "missing": 0},
        {"spike": 1, "sustained": 1, "too_few": 2},
        {"spike": 25, "sustained": 3, "too_few": 2, "missing": 5},
        {"spike": 1, "sustained": 3, "missing": 5},
        {"spike": 1, "sustained": 3, "missing": 5},
    ])
    assert main([*paths, "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["all"]
    assert [row["name"] for row in rows if "duration_regression" in row] == ["sustained"]


def test_multiple_testcases_in_single_report_are_not_multiple_runs(tmp_path, capsys):
    path = tmp_path / "single.xml"
    path.write_text('<testsuite><testcase name="same" time="1"/>'
                    '<testcase name="same" time="1"/>'
                    '<testcase name="same" time="5"/>'
                    '<testcase name="same" time="5"/></testsuite>')
    assert main([str(path), "--json"]) == 0
    row = json.loads(capsys.readouterr().out)["all"][0]
    assert "duration_regression" not in row


def test_odd_middle_and_nonpassing_measurements_are_ignored(tmp_path, capsys):
    paths = reports(tmp_path, [
        {"slow": 1, "failing": 1, "skipping": 1},
        {"slow": 1, "failing": 1, "skipping": 1},
        {"slow": 100, "failing": 100, "skipping": 100},
        {"slow": 2},
        {"slow": 2},
    ])
    for path in paths[-2:]:
        with open(path) as source:
            body = source.read()
        body = body.replace(
            "</testsuite>",
            '<testcase name="failing" time="5"><failure/></testcase>'
            '<testcase name="skipping" time="5"><skipped/></testcase></testsuite>',
        )
        with open(path, "w") as target:
            target.write(body)
    assert main([*paths, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    by_name = {row["name"]: row for row in payload["all"]}
    assert by_name["slow"]["duration_regression"] == {
        "baseline_median": 1.0, "recent_median": 2.0,
    }
    assert all("duration_regression" not in by_name[name]
               for name in ["failing", "skipping"])

    assert main([*paths, "--exclude", "^slow$", "--json"]) == 0
    assert all(row["name"] != "slow" for row in json.loads(capsys.readouterr().out)["all"])

    assert main([*paths, "--quiet"]) == 0
    assert "Duration regressions" not in capsys.readouterr().out


def test_surefire_retry_timings_do_not_change_duration_samples_or_flaky_gate(tmp_path, capsys):
    paths = reports(tmp_path, [
        {"stable_retry": 1, "slowing_retry": 1, "exhausted": 1},
        {"stable_retry": 1, "slowing_retry": 1, "exhausted": 1},
    ])
    for index, (failure, rerun) in enumerate(
        [("failure", "rerunFailure"), ("error", "rerunError")], start=2
    ):
        path = tmp_path / f"run-{index}.xml"
        path.write_text(f"""<testsuite xmlns="urn:maven:surefire">
            <testcase name="stable_retry" time="1">
                <flakyFailure time="100"/><flakyError time="200"/>
            </testcase>
            <testcase name="slowing_retry" time="2">
                <flakyFailure time="400"/><flakyError time="800"/>
            </testcase>
            <testcase name="exhausted" time="100">
                <{failure}/><{rerun} time="500"/>
            </testcase>
        </testsuite>""", encoding="utf-8")
        paths.append(str(path))
        # Surefire stores the final successful run's time on the testcase;
        # only the failed retry children (and exhausted cases) are excluded.
        assert report_durations(parse_report(str(path))) == {
            "stable_retry": 1.0, "slowing_retry": 2.0,
        }

    assert main([*paths, "--json", "--fail-on-flaky"]) == 1
    payload = json.loads(capsys.readouterr().out)
    rows = {row["name"]: row for row in payload["all"]}
    assert {row["name"] for row in payload["flaky"]} == set(rows)
    assert rows["slowing_retry"]["duration_regression"] == {
        "baseline_median": 1.0, "recent_median": 2.0,
    }
    assert "duration_regression" not in rows["stable_retry"]
    assert "duration_regression" not in rows["exhausted"]
    for name in ("stable_retry", "slowing_retry"):
        row = rows[name]
        assert (row["passes"], row["fails"], row["retries"], row["runs"]) == (4, 4, 4, 8)
    row = rows["exhausted"]
    assert (row["passes"], row["fails"], row["retries"], row["runs"]) == (2, 4, 2, 6)

    assert main([*paths, "--fail-on-flaky"]) == 1
    warnings = capsys.readouterr().out.split("Duration regressions (median passing duration):")[1]
    assert "slowing_retry: 1.00s -> 2.00s" in warnings
    assert "stable_retry" not in warnings
    assert "exhausted" not in warnings


def test_retry_marked_passing_timings_are_excluded(tmp_path, capsys):
    paths = []
    for index in range(4):
        retry = (
            '<test-method name="test" status="PASS" duration-ms="100000" retried="true"/>'
            if index >= 2 else ""
        )
        path = tmp_path / f"testng-{index}.xml"
        path.write_text(f"""<testng-results><suite><test><class name="Test">
            {retry}
            <test-method name="test" status="PASS" duration-ms="1000"/>
        </class></test></suite></testng-results>""", encoding="utf-8")
        paths.append(str(path))
        assert report_durations(parse_report(str(path))) == {"Test::test": 1.0}

    assert main([*paths, "--json", "--fail-on-flaky"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["flaky"] == []
    row = payload["all"][0]
    assert row["name"] == "Test::test"
    assert "duration_regression" not in row
