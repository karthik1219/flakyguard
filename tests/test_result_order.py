import pytest

from flakyguard.core import parse_report


@pytest.mark.parametrize("failure", ["failure", "error"])
def test_result_does_not_depend_on_junit_element_order(tmp_path, failure):
    report = tmp_path / "results.xml"
    report.write_text(
        "<testsuite>"
        f'<testcase name="first"><{failure}/><skipped/></testcase>'
        f'<testcase name="last"><skipped/><{failure}/></testcase>'
        '<testcase name="skip"><skipped/></testcase>'
        "</testsuite>"
    )
    assert [result.status for result in parse_report(str(report))] == [
        "failed", "failed", "skipped",
    ]
