import json

import pytest

from flakyguard.cli import main
from flakyguard.core import TestResult, parse_report


def test_allure_result_uses_full_name_and_elapsed_seconds(tmp_path):
    path = tmp_path / "one-result.json"
    path.write_text("""{
        "name": "pay", "fullName": "CardTest#pay", "status": "passed",
        "start": 1700000000000, "stop": 1700000001250,
        "steps": [{"status": "failed"}]
    }""")
    assert parse_report(str(path)) == [TestResult("CardTest#pay", "passed", 1.25)]


@pytest.mark.parametrize("status, expected", [
    ("passed", "passed"), ("failed", "failed"), ("broken", "failed"),
    ("skipped", "skipped"), ("unknown", "skipped"),
])
def test_allure_status_and_missing_timing(tmp_path, status, expected):
    path = tmp_path / "test-result.json"
    path.write_text(json.dumps({"name": "refund", "status": status}))
    assert parse_report(str(path)) == [TestResult("refund", expected, 0.0)]


def test_allure_unfinished_result_does_not_count_as_a_pass_or_failure(tmp_path):
    from flakyguard import parse_allure_json

    path = tmp_path / "unfinished-result.json"
    path.write_text('{"name":"pending","start":2000,"stop":1000}')
    assert parse_allure_json(str(path)) == [TestResult("pending", "skipped", 0.0)]


def test_allure_parameter_variants_do_not_create_false_flakes(tmp_path):
    path = tmp_path / "case-result.json"

    def name_for(card, run):
        params = [
            {"name": "method", "value": card, "mode": "masked"},
            {"name": "run", "value": str(run), "excluded": True},
            {"name": "region", "value": "EU"},
        ]
        if run == 2:
            params.reverse()
        path.write_text(json.dumps({"name": "pay", "status": "passed", "parameters": params}))
        return parse_report(str(path))[0].name

    name = name_for("card-one", 1)
    assert name == name_for("card-one", 2)
    assert name != name_for("card-two", 1)
    assert "card-one" not in name


def test_allure_files_and_directories_compare_runs(tmp_path, capsys):
    dirs, files = [], []
    for i, status in enumerate(("passed", "failed", "broken")):
        folder = tmp_path / str(i)
        folder.mkdir()
        path = folder / "a-result.json"
        path.write_text(json.dumps({
            "uuid": str(i), "name": "pay", "fullName": "Card#pay", "status": status,
            "start": 0, "stop": (i + 1) * 250,
        }))
        (folder / "b-result.json").write_text('{"name":"pay","fullName":"Cash#pay","status":"passed"}')
        (folder / "id-container.json").write_text("{}")
        (folder / "other-attachment.json").write_text("not a result")
        dirs.append(str(folder))
        files.append(str(path))

    assert main([*files, "--json", "--fail-on-flaky"]) == 1
    (row,) = json.loads(capsys.readouterr().out)["flaky"]
    assert (row["name"], row["passes"], row["fails"], row["avg_duration"]) == ("Card#pay", 1, 2, 0.5)

    assert main([*dirs, "--ctrf"]) == 0
    result = json.loads(capsys.readouterr().out)["results"]
    assert [t["name"] for t in result["tests"]] == ["Card#pay", "Cash#pay"]
    assert result["tests"][0]["duration"] == 750
    history = result["extra"]["flakyguard.history"]
    assert history["reportCount"] == 3
    assert [t["name"] for t in history["tests"] if t["flaky"]] == ["Card#pay"]


@pytest.mark.parametrize("content", ["{", "[]", "{}", '{"name":"pay","status":"oops"}'])
def test_malformed_allure_file_reports_its_path(tmp_path, capsys, content):
    path = tmp_path / "bad-result.json"
    path.write_text(content)
    assert main([str(path), "--json"]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "Traceback" not in captured.err
    assert "Allure" in captured.err and str(path) in captured.err


def test_allure_directory_ignores_metadata_and_keeps_xml_reports(tmp_path, capsys):
    (tmp_path / "metadata-attachment.xml").write_text("<incomplete")
    (tmp_path / "environment.xml").write_text("<environment/>")
    (tmp_path / "junit.xml").write_text('<testsuite><testcase name="pay"/></testsuite>')
    (tmp_path / "a-result.json").write_text('{"name":"pay","status":"failed"}')
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "extra-result.json").write_text("not a report")
    assert main([str(tmp_path), "--ctrf", "--min-runs", "2"]) == 0
    history = json.loads(capsys.readouterr().out)["results"]["extra"]["flakyguard.history"]
    assert history["reportCount"] == 2
    (row,) = history["tests"]
    assert row["name"] == "pay" and row["flaky"]


def test_recursive_directory_keeps_allure_runs_separate(tmp_path, capsys):
    dirs = []
    for name, status in (("b", "failed"), ("a", "passed")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "environment.xml").write_text("not a report")
        (folder / "file-attachment.xml").write_text("not a report")
        (folder / "one-result.json").write_text(json.dumps({"name": "pay", "status": status}))
        (folder / "two-result.json").write_text('{"name":"refund","status":"passed"}')
        dirs.append(folder)

    assert main([*(str(folder) for folder in sorted(dirs)), "--ctrf", "--min-runs", "2"]) == 0
    expected = json.loads(capsys.readouterr().out)
    assert main([str(tmp_path), "--recursive", "--ctrf", "--min-runs", "2"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == expected
    history = result["results"]["extra"]["flakyguard.history"]
    assert history["reportCount"] == 2
