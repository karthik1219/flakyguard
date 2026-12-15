# FlakyGuard

**Find your flaky tests before they find your release.**

FlakyGuard compares JUnit / TestNG XML reports from repeated CI runs and ranks
tests by how often they flip between pass and fail. A test that always fails is
broken. A test that sometimes passes is flaky — and that's the one quietly
eating your team's trust in CI.

Built by an SDET with 10+ years of Selenium/TestNG/Cucumber work in financial
services, where a flaky suite means a missed release window.

## Install

```bash
git clone https://github.com/karthik1219/flakyguard
cd flakyguard
pip install -e .
flakyguard examples/run1.xml examples/run2.xml examples/run3.xml examples/run4.xml examples/run5.xml
```

## Usage

Point it at the report XML from several runs of the same suite:

```bash
flakyguard run1.xml run2.xml run3.xml run4.xml run5.xml
```

```
FLAKE  PASS  FAIL  TEST
0.971  3     2     LoginTest::validLoginTimesOut
0.722  4     1     CheckoutTest::payWithSavedCard

2 flaky test(s) out of 148 tracked.
```

Works with reports from:

- **TestNG** (`testng-results.xml`)
- **JUnit / Surefire** (Maven, Gradle)
- **pytest** (`--junitxml`)
- **Jest, Go, .NET** and anything else emitting JUnit XML

### CI gate

Fail the build when flakiness crosses your line:

```bash
flakyguard reports/*.xml --fail-on-flaky
```

### JSON output

```bash
flakyguard reports/*.xml --json
```

### Options

| Flag | Meaning |
|---|---|
| `--min-runs N` | Runs required before a test can be called flaky (default 3) |
| `--json` | Machine-readable output |
| `--fail-on-flaky` | Exit 1 if any flaky test is found |
| `--top N` | Show only the N highest flake scores in the table (default: all) |

## How the score works

Flake score is the entropy of a test's pass/fail split: `0` means perfectly
stable (always passes *or* always fails), `1` means a coin flip. Tests are
only flagged flaky if they both passed and failed across at least `--min-runs`
runs, so one bad deploy doesn't brand a test flaky forever.

## Roadmap

- [ ] Quarantine list export (TestNG suite XML / pytest markers)
- [ ] Flakiness trend over time (is it getting worse?)
- [ ] Retry-aware parsing (TestNG `retried` status)
- [ ] GitHub Action wrapper
- [ ] HTML report

## Contributing

Contributions welcome — especially new report formats and real-world report
samples (anonymized). See [CONTRIBUTING.md](CONTRIBUTING.md). Issues labeled
`good first issue` are a great place to start.

## License

MIT
