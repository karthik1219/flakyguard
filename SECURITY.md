# Security Policy

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately through GitHub's private vulnerability reporting:

1. Open the [Security tab](https://github.com/karthik1219/flakyguard/security) of this repository.
2. Click **Report a vulnerability**.
3. Describe the issue.

That channel keeps the report visible only to the maintainer until a fix is ready.

## What to include

- What the problem is and what an attacker could do with it.
- The FlakyGuard version (`flakyguard --version`) and your Python version.
- The smallest report file or command that reproduces it. Attach the XML if you can.
- Anything you already know about a fix.

## Scope

FlakyGuard reads XML report files produced by test runners, so the areas most worth reporting are:

- Crashes, hangs or excessive memory use caused by a crafted or malformed report file.
- Code execution or file access triggered by the contents of a report (for example XML entity tricks).
- Anything that writes outside the paths you asked for, such as the `--html` output path.

Reports about the accuracy of the flake score, the table layout, or a parser missing a runner's format are ordinary bugs, not security issues. Please open a normal issue for those.

## What to expect

This is a small, maintainer-run project, so there is no paid response window. You can expect an acknowledgement within about a week, and a fix or a clear explanation of why something is not a vulnerability. Please give the maintainer a reasonable chance to ship a fix before publishing details.
