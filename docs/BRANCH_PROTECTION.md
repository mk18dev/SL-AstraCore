# Main branch protection

The workflow itself is implemented in `.github/workflows/ci.yml`. GitHub branch
protection is a separate repository setting; this document records what is
actually applied to `main`, how it is verified, and how to apply it.

## Current state (2026-12-11)

**Applied, and bypassed by this account's direct push.** On 2026-12-11 22:19 UTC a
push to `main` answered:

```
remote: Bypassed rule violations for refs/heads/main:
remote: - Required status check "CI required gate" is expected.
```

GitHub only prints that when a stored rule requires the check, so the rule exists
and requires **CI required gate** on `main`. The same push landed, which means
the pusher may bypass it: `enforce_admins` is off, or the account has a bypass.
The push itself ran CI, and that commit's run finished green, so nothing was
merged red - but the ordering was not enforced by the server.

Reading the rule with this repository's automation credential still returns
**404**. That credential is a `supremeloki` token with `push` (not `admin`) on
`mk18dev/SL-AstraCore`, and GitHub answers 404 to non-admins instead of listing
the rule, so the exact `enforce_admins` / `strict` values remain unverified from
here. The last admin read-back is from 2026-12-03 (below); re-run
`scripts/enable_branch_protection.ps1 -VerifyOnly` from an admin account to
confirm the current values.

Consequence, measured: a green workflow is only a gate when the rule says so. A
direct push from a bypassing account is accepted regardless of CI state; a pull
request from anyone else is not.

## The rule to apply

- Require status checks: **CI required gate** (the aggregate job - it fails when
  any of test/security/docker/codeql/performance/ui/web fails)
- Require branches to be up to date (`strict`): **on**
- Apply to administrators (`enforce_admins`): **on**
- Require a pull request: off while the repository has one maintainer; turning
  it on with `enforce_admins` and no reviewer would deadlock every merge.
- Required approving reviews: 0 for the same reason, and because a solo
  maintainer cannot approve their own pull request.
- Block force pushes, block branch deletion, require conversation resolution.

`enforce_admins` is the setting that matters: with it off, the maintainer's
direct push bypasses the required check, which is exactly what happened on
2026-12-10 (GitHub printed "Bypassed rule violations - Required status check is
expected") while the job itself was green.

## Applying and verifying it

The account that owns the repository runs:

```powershell
$env:GITHUB_ADMIN_TOKEN = "<repo admin token>"
pwsh -File scripts/enable_branch_protection.ps1
pwsh -File scripts/enable_branch_protection.ps1 -VerifyOnly
```

`-VerifyOnly` reads the rule back; the write path prints the same read-back.
Nothing here is inferred from a green Actions run.

Historical read-back (2026-12-03, admin credential):

```
GET /repos/mk18dev/SL-AstraCore/branches/main/protection   -> 200
allow_force_pushes.enabled  = false
allow_deletions.enabled     = false
enforce_admins.enabled      = false
required_pull_request_reviews = null
required_status_checks.strict   = false
required_status_checks.contexts = ["CI required gate"]
```
