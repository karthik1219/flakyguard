# Contributing to FlakyGuard

Thanks for helping make CI trustworthy again.

## Quick start

```bash
git clone https://github.com/karthik1219/flakyguard
cd flakyguard
pip install -e .
pip install pytest ruff==0.16.9
pytest
ruff check .
```

## Good first contributions

- Add a parser for a report format we don't handle yet (NUnit, xUnit, Allure)
- Share an anonymized report sample that parses wrong, as a failing test
- Improve the table output (colors, sorting, top-N)
- Docs: usage examples for your CI system (Jenkins, Azure DevOps, GitHub Actions)

## Guidelines

- Keep the core dependency-free (standard library only)
- Every parser change needs a test with a small sample report
- One feature per pull request, with a clear title

## Code of conduct

Be kind. Assume good faith. Flaky tests make everyone grumpy; people shouldn't.
