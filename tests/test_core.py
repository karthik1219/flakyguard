from pathlib import Path

from flakyguard.core import TestResult, analyze, flake_score, parse_junit_xml, parse_testng_xml

JUNIT = """<?xml version="1.0"?>
<testsuite name="suite">
  <testcase classname="LoginTest" name="validLogin" time="0.5"/>
  <testcase classname="LoginTest" name="flakyLogin" time="1.2">
    <failure message="timeout"/>
  </testcase>
  <testcase classname="LoginTest" name="skippedOne"><skipped/></testcase>
</testsuite>
"""

TESTNG = """<?xml version="1.0"?>
<testng-results>
  <suite name="Suite"><test name="Test"><class name="CheckoutTest">
    <test-method name="pay" status="PASS" duration-ms="800"/>
    <test-method name="setUp" status="PASS" duration-ms="10" is-config="true"/>
  </class></test></suite>
</testng-results>
"""


def test_parse_junit(tmp_path):
    p = tmp_path / "junit.xml"
    p.write_text(JUNIT)
    results = parse_junit_xml(str(p))
    assert [(r.name, r.status) for r in results] == [
        ("LoginTest::validLogin", "passed"),
        ("LoginTest::flakyLogin", "failed"),
        ("LoginTest::skippedOne", "skipped"),
    ]


def test_parse_testng_skips_config(tmp_path):
    p = tmp_path / "testng-results.xml"
    p.write_text(TESTNG)
    results = parse_testng_xml(str(p))
    assert len(results) == 1
    assert results[0].name == "CheckoutTest::pay" and results[0].status == "passed"


def test_testng_keeps_same_named_methods_in_different_classes_separate(tmp_path):
    p = tmp_path / "testng-results.xml"
    p.write_text("""<testng-results xmlns="urn:testng">
      <suite><test>
        <class name="CardTest"><test-method name="pay" status="PASS"/></class>
        <class name="CashTest"><test-method name="pay" status="FAIL"/></class>
      </test></suite>
    </testng-results>""")
    rows = analyze(parse_testng_xml(str(p)), min_runs=2)
    assert {(r["name"], r["passes"], r["fails"]) for r in rows} == {
        ("CardTest::pay", 1, 0),
        ("CashTest::pay", 0, 1),
    }


def test_testng_falls_back_to_method_name_without_a_class_name(tmp_path):
    p = tmp_path / "testng-results.xml"
    p.write_text('<testng-results><class><test-method name="pay" status="PASS"/></class></testng-results>')
    assert parse_testng_xml(str(p))[0].name == "pay"


def test_testng_retries_count_attempts_without_promoting_ordinary_skips():
    path = Path(__file__).parents[1] / "examples" / "testng-retries.xml"
    results = parse_testng_xml(str(path))
    rows = {r["name"]: r for r in analyze(results, min_runs=2)}
    assert set(rows) == {f"CheckoutTest::{name}" for name in ("pay", "refund", "cancel", "login")}
    pay = rows["CheckoutTest::pay"]
    assert (pay["passes"], pay["fails"], pay["skips"]) == (1, 1, 0)
    assert pay["flaky"] and pay["flake_score"] == 1.0
    assert pay["avg_duration"] == 1.0
    refund = rows["CheckoutTest::refund"]
    cancel = rows["CheckoutTest::cancel"]
    login = rows["CheckoutTest::login"]
    assert refund["fails"] == 2 and not refund["flaky"]
    assert cancel["skips"] == 1 and cancel["runs"] == 0
    assert login["runs"] == 1 and not login["flaky"]
    assert not any(r["flaky"] for r in analyze(results))  # default minimum is three


def test_flake_score():
    assert flake_score(10, 0) == 0.0
    assert flake_score(5, 5) == 1.0
    assert 0 < flake_score(9, 1) < 1


def test_analyze_flags_only_mixed_results():
    results = (
        [TestResult("stable", "passed")] * 5
        + [TestResult("flaky", "passed")] * 3
        + [TestResult("flaky", "failed")] * 2
        + [TestResult("broken", "failed")] * 5
    )
    report = {r["name"]: r for r in analyze(results)}
    assert report["flaky"]["flaky"] is True
    assert report["stable"]["flaky"] is False
    assert report["broken"]["flaky"] is False  # always failing is broken, not flaky
