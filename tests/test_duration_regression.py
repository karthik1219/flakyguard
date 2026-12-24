import json

from flakyguard.cli import main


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
