import json

import pytest

from flakyguard.core import analyze, parse_report


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-2", "1e999"])
def test_invalid_times_stay_finite_in_summary(tmp_path, value):
    junit = tmp_path / "junit.xml"
    junit.write_text(
        f'<testsuite><testcase name="a" time="{value}">'
        f'<flakyFailure time="{value}"/></testcase></testsuite>'
    )
    testng = tmp_path / "testng.xml"
    testng.write_text(
        f'<testng-results><test-method name="b" status="PASS" duration-ms="{value}"/>'
        '<test-method name="c" status="PASS" duration-ms="125"/></testng-results>'
    )
    results = parse_report(str(junit)) + parse_report(str(testng))
    assert [result.duration for result in results] == [0.0, 0.0, 0.0, 0.125]
    json.dumps(analyze(results), allow_nan=False)
