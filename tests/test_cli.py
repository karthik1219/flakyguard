import pytest

from flakyguard.cli import main


def _report(tmp_path, run, failing):
    cases = "".join(
        f'<testcase classname="T" name="t{i}">{"<failure/>" if i in failing else ""}</testcase>'
        for i in range(3)
    )
    p = tmp_path / f"run{run}.xml"
    p.write_text(f'<?xml version="1.0"?><testsuite name="s">{cases}</testsuite>')
    return str(p)


@pytest.fixture
def reports(tmp_path):
    # Over 6 runs: t0 fails 3 times (score 1.0), t1 twice (0.9183), t2 once (0.65).
    fails = [{0, 1, 2}, {0, 1}, {0}, set(), set(), set()]
    return [_report(tmp_path, n, f) for n, f in enumerate(fails)]


def _table_rows(out):
    return [line.split()[-1] for line in out.splitlines() if "::" in line]


def test_top_limits_table_to_highest_scores(reports, capsys):
    assert main(reports + ["--top", "2"]) == 0
    out = capsys.readouterr().out
    assert _table_rows(out) == ["T::t0", "T::t1"]
    assert "3 flaky test(s) out of 3 tracked." in out


def test_without_top_table_shows_all(reports, capsys):
    main(reports)
    assert _table_rows(capsys.readouterr().out) == ["T::t0", "T::t1", "T::t2"]


def test_top_rejects_zero(reports, capsys):
    with pytest.raises(SystemExit) as exc:
        main(reports + ["--top", "0"])
    assert exc.value.code == 2
    assert "--top must be a positive integer" in capsys.readouterr().err
