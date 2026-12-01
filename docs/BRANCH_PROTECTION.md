# Main branch protection

The workflow itself is implemented in .github/workflows/ci.yml. GitHub branch
protection is a separate repository setting; this document records what is
actually applied to `main` and what to tighten when the repository grows.

## Applied settings (verified 2026-12-01)

Classic branch protection on `main` is active. The rule is deliberately minimal,
because this repository currently has one maintainer whose normal flow is a
direct push to `main`:

- Block force pushes: **on**
- Block branch deletion: **on**
- Require a pull request before merging: **off** for now
- Require status checks to pass before merging: **off** for now
- Require branches to be up to date: **off** for now
- Require conversation resolution: **off** for now
- Apply the rules to administrators (`enforce_admins`): **off**

The CI required gate still runs on every push and is the release signal, but it
is not a merge gate while direct pushes are the flow.

## Tightening it later

When a second maintainer is available, turn on:

- Require a pull request before merging.
- Required approving reviews: 0 initially, then 1.
- Require status checks to pass, selecting the aggregate **CI required gate**
  (it already covers the platform/Python matrix, lint, typing, coverage, wheel
  build/install, Docker smoke test, CodeQL, and dependency audit; requiring the
  aggregate avoids a second, drifting list of job names).
- Require branches to be up to date.
- Require conversation resolution.
- `enforce_admins` on, with no broad bypass list.

## Verification

The setting was confirmed by reading it back, not by assuming the write worked:

```
GET /repos/mk18dev/SL-AstraCore/branches/main/protection   -> 200
allow_force_pushes.enabled  = false
allow_deletions.enabled     = false
enforce_admins.enabled      = false
required_pull_request_reviews = null
```

A green Actions run is not proof that `main` is protected; only this read-back
is. The 2026-11-23 note that the integration was read-only is obsolete: the
repository credential now has administration access, which is what enabled the
rule.
