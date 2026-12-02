# Main branch protection

The workflow itself is implemented in .github/workflows/ci.yml. GitHub branch
protection is a separate repository setting; this document records what is
actually applied to `main` and what to tighten when the repository grows.

## Applied settings (verified 2026-12-03)

Classic branch protection on `main` is active. The rule is deliberately minimal,
because this repository currently has one maintainer whose normal flow is a
direct push to `main`:

- Block force pushes: **on**
- Block branch deletion: **on**
- Require a pull request before merging: **off** for now
- Require status checks to pass before merging: **on**, for the aggregate
  **CI required gate** only
- Require branches to be up to date: **off** for now
- Require conversation resolution: **off** for now
- Apply the rules to administrators (`enforce_admins`): **off**

Because `enforce_admins` is off, the maintainer's direct pushes still work even
while a run is in flight; the required check gates pull requests and any future
non-admin contributor. `strict` is off so a merge does not need a rebase for
every unrelated push.

## Tightening it later

When a second maintainer is available, turn on:

- Require a pull request before merging.
- Required approving reviews: 0 initially, then 1.
- Require branches to be up to date (`strict`).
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
required_status_checks.strict   = false
required_status_checks.contexts = ["CI required gate"]
```

A green Actions run is not proof that `main` is protected; only this read-back
is. The 2026-11-23 note that the integration was read-only is obsolete: the
repository credential now has administration access, which is what enabled the
rule.
