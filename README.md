# FlakyGuard

**Find your flaky tests before they find your release.**

FlakyGuard compares JUnit / TestNG XML and Allure JSON from repeated CI runs.
It ranks tests by how often they flip between pass and fail. A test that always fails is
broken. A test that sometimes passes is flaky — and that's the one quietly
eating your team's trust in CI.

Built by an SDET with 10+ years of Selenium/TestNG/Cucumber work in financial
services, where a flaky suite means a missed release window.

```
$ flakyguard run1.xml run2.xml run3.xml run4.xml run5.xml

FLAKE  PASS  FAIL  AVG      TEST
0.971  3     2     1.20s    LoginTest::validLoginTimesOut

1 flaky test(s) out of 3 tracked.
```

## Install

```bash
git clone https://github.com/karthik1219/flakyguard
cd flakyguard
pip install -e .
flakyguard examples/run1.xml examples/run2.xml examples/run3.xml examples/run4.xml examples/run5.xml
```

## Usage

Pass reports from several runs of the same suite.

```bash
flakyguard run1.xml run2.xml run3.xml run4.xml run5.xml
```

```
FLAKE  PASS  FAIL  AVG      TEST
0.971  3     2     1.20s    LoginTest::validLoginTimesOut

1 flaky test(s) out of 3 tracked.
```

Use `-` once to read a complete XML report from standard input. You can
combine it with files from earlier runs:

```bash
flakyguard run1.xml run2.xml - < run3.xml
```

Works with reports from:

- **TestNG** (`testng-results.xml`)
- **JUnit / Surefire** (Maven, Gradle)
- **pytest** (`--junitxml`)
- **Jest, Go, .NET** and anything else emitting JUnit XML
- **Allure** (`*-result.json` files or results directories)

Show  the  10  highest-scoring  tests,  sorted  by  failure  count  (--sort  score|name|fails|duration):

    flakyguard  run1.xml  run2.xml  run3.xml  --top  10  --sort  fails
  
### Allure results

Pass one results directory per run, in run order. You can also pass individual
[`*-result.json` files](https://allurereport.org/docs/how-it-works-test-result-file/).

```bash
flakyguard run1/allure-results run2/allure-results run3/allure-results --json
```

FlakyGuard groups tests by `fullName` (falling back to `name`). Parameterized
cases get a short hash of their non-excluded parameters so different inputs
stay separate without printing parameter values. `broken` counts as failed.
`unknown` and missing statuses count as skipped. Durations come from `stop`
minus `start` in milliseconds, converted to seconds.

### CTRF export

Pass reports in run order and use `--ctrf` to write
[Common Test Report Format](https://www.ctrf.io/docs/specification/overview) JSON:

```bash
flakyguard run1.xml run2.xml run3.xml --ctrf > ctrf-report.json
```

The standard `results.tests` and `results.summary` describe only the last
input report; durations are in milliseconds and unavailable run timestamps
are zero. Two separate runs are not retries of the same test. The comparison
across all input reports is in `results.extra["flakyguard.history"]`. Its
`tests` use the same score and failure filters as `--json`; the standard
last-run results stay unfiltered. In a directory, XML reports are processed
in filename order, followed by all Allure results as one report. CI gate
flags still use the cross-run comparison.

### CI gate

Fail the build when flakiness crosses your line:

```bash
flakyguard reports/*.xml --fail-on-flaky
```
#### GitHub Actions

In the same workflow, have an existing `test` job run the tests repeatedly (for
example, as a matrix). Upload one XML report per repetition (at least three), even when a test
fails, as a uniquely named artifact such as `junit-1` or `junit-2`. Add this
job under `jobs:` in a repository containing the FlakyGuard source:

```yaml
flaky-gate:
  needs: test
  if: ${{ !cancelled() }}
  runs-on: ubuntu-latest
  steps:
    - uses: actions/checkout@v4
    - uses: actions/download-artifact@v4
      with: { pattern: "junit-*", path: reports }
    - run: python -m pip install .
    - run: |
        mapfile -d '' reports < <(find reports -type f -name '*.xml' -print0)
        (( ${#reports[@]} >= 3 )) || { echo "Expected at least three XML reports" >&2; exit 1; }
        flakyguard "${reports[@]}" --fail-on-flaky
```

The gate runs after failed tests too, fails if fewer than three reports are
available, and exits nonzero when FlakyGuard finds a flaky test. It does not
turn an upstream test failure into a success. Three reports are enough for the gate to
run, but do not prove that every repetition uploaded a report. If every report
is required, compare the number of XML files with the expected repetition count.

#### Jenkins

Use `stash` / `unstash` (or `copyArtifacts`) to gather XML reports across runs into `reports/`, then run:

```bash
flakyguard reports/*.xml --fail-on-flaky
```

#### GitLab CI

Add this job to `.gitlab-ci.yml` in the FlakyGuard checkout. It runs the
same suite three times and writes one JUnit report per run. A failed
test still produces a report, so the comparison runs before the job fails.

```yaml
flaky-gate:
  image: python:3.12
  script:
    - python -m pip install . pytest
    - |
      result=0
      for run in 1 2 3; do
        python -m pytest --junitxml="run-$run.xml" || result=$?
      done
      flakyguard run-1.xml run-2.xml run-3.xml --fail-on-flaky || exit $?
      exit "$result"
```

#### Azure DevOps

Use this job under `jobs:` in `azure-pipelines.yml`. It checks out FlakyGuard
and compares three JUnit reports from the same job. If the suite fails
consistently, the saved pytest exit code still fails the job.

```yaml
- job: flaky_gate
  pool:
    vmImage: ubuntu-latest
  steps:
    - task: UsePythonVersion@0
      inputs:
        versionSpec: '3.12'
    - bash: |
        set -e
        python -m pip install . pytest
        result=0
        for run in 1 2 3; do
          python -m pytest --junitxml="run-$run.xml" || result=$?
        done
        flakyguard run-1.xml run-2.xml run-3.xml --fail-on-flaky || exit $?
        exit "$result"
```

You can mix directories and individual report paths. Each `*.xml` report
directly inside a directory counts as one run. If Allure results are present,
FlakyGuard ignores `environment.xml` and `*-attachment.xml`. Subdirectories
are skipped.

### JSON output

```bash
flakyguard reports/*.xml --json
```

### Markdown output

```bash
flakyguard reports/*.xml --markdown
```

Prints a GitHub-flavored Markdown table (score, passes, fails, average
duration, test) that can be pasted into a pull request comment. Pipes in
test names are escaped.

### HTML report

```sh
flakyguard reports/*.xml --html report.html
```

Open the report in a browser or keep the file as a CI artifact. It needs no
external assets and includes every matching flaky test, highest score first.
`--min-score` and `--fail-on-flaky` still apply.

### pre-commit

Add this to `.pre-commit-config.yaml`. Replace the placeholder with a commit
or release tag that contains `.pre-commit-hooks.yaml`; `v0.2.0` does not
include the hook.

```yaml
repos:
  - repo: https://github.com/karthik1219/flakyguard
    rev: <commit-or-tag-containing-the-hook>
    hooks:
      - id: flakyguard
        stages: [manual]
```

After generating at least three XML reports from repeated runs of the same
suite, pass them all to the hook, even if they are not staged:

```bash
pre-commit run flakyguard --hook-stage manual --verbose --files reports/run1.xml reports/run2.xml reports/run3.xml
```

The hook reports flaky tests without failing by default. To fail when it finds
one, add `args: [--fail-on-flaky]` under the hook entry.

### Options

| Flag | Meaning |
|---|---|
| `--version` | Print the package version and exit without reading reports |
| `--min-runs N` | Runs required before a test can be called flaky (default 3) |
| `--include REGEX` | Track only tests whose full name matches a Python regular expression, e.g. `--include '^LoginTest::'`. |
| `--exclude REGEX` | Ignore matching tests, e.g. `--exclude 'slow$'`. Exclusions win if both patterns match. Both filters apply before scoring and CI checks. |
| `--min-score SCORE` | Filter reports and the CI gate to scores at or above this value, from 0 to 1 (default 0). This also filters JSON’s `all` list. |
| `--min-fails N` | Only report tests that failed at least N times (N ≥ 1). Composes with `--min-score` across table, JSON, CSV, Markdown, HTML, and `--fail-on-flaky`. |
| `--top N` | Select the N highest scores before sorting the table. Does not limit JSON, CSV, Markdown, or HTML. |
| `--sort score\|name\|fails\|duration` | Table order by highest score (default), name A-Z, or most failures. Ties retain score order. Exports are unchanged. `duration` sorts slowest first. |
| `--csv` | Export matching flaky tests in descending score order, including a header. Mutually exclusive with JSON, Markdown, and HTML. |
| `--html PATH` | Write a standalone HTML report, highest score first. Mutually exclusive with CSV, JSON, and Markdown. |
| `--json` | Machine-readable output |
| `--markdown` | GitHub-flavored Markdown table for PR comments. Mutually exclusive with CSV, JSON, and HTML. |
| `--fail-on-flaky` | Exit 1 if any flaky test meets the minimum score |
| `--max-flaky N` | Exit 1 if more than N flaky tests are found (CI flaky budget; N ≥ 0) |
| `--show-all` | Table also lists stable tests, not only flaky ones |

## How the score works

Flake score is the entropy of a test's pass/fail split: `0` means perfectly


stable (always passes *or* always fails), `1` means a coin flip. Tests are
only flagged flaky if they both passed and failed across at least `--min-runs`
runs.

TestNG methods are grouped by `Class::method` when the class name is available.
Each attempt counts as a run. A `SKIP` marked `retried="true"`
counts as a failed attempt. Ordinary skips stay out of the score, and
configuration methods are ignored. A failure followed by a successful retry
scores 1.0, but still needs a third attempt to meet the default threshold.
Try `flakyguard examples/testng-retries.xml --min-runs 2` to see `CheckoutTest::pay`
flagged while `CheckoutTest::refund` (two failed attempts) stays off the list.

FlakyGuard warns on stderr when a tracked test appears in every input report
and all its results are skips. The warning leaves the report and exit status
unchanged.

## Roadmap

- [ ] Quarantine list export (TestNG suite XML / pytest markers)
- [ ] Flakiness trend over time (is it getting worse?)
- [x] Retry-aware parsing (TestNG `retried` status)
- [ ] GitHub Action wrapper
- [x] HTML report

## Contributing

Contributions welcome — especially new report formats and real-world report
samples (anonymized). See [CONTRIBUTING.md](CONTRIBUTING.md). Issues labeled
`good first issue` are a great place to start.
Good-first-issues are open — please take one at a time so more people can contribute.


## License

MIT

Save the default table with `flakyguard reports/*.xml --output report.txt`, or add
`--json`, `--csv`, or `--markdown` to select a format. The report goes to the file
and a confirmation goes to stderr; the standard output stays empty.
