# Deploy the dashboard to Vercel the way the hosted profile expects.
#
# Three steps, in this order, because the graph snapshot must describe the tree
# that is actually uploaded:
#   1. stage `git archive HEAD` (no venv, no node_modules, LF line endings),
#   2. index that staged tree into deploy/ with the SQLite backend,
#   3. deploy the staged directory, not the checkout.
#
# Building the snapshot from the checkout instead would record the CRLF sizes of
# this Windows working copy (and the files `.vercelignore` removes from the
# upload), so the runtime fingerprint would never match and every cold instance
# would fall back to a full scan. The source changes and the `deploy/` artifacts
# therefore have to be committed before staging.
#
#   pwsh -File scripts/deploy_vercel.ps1
#   pwsh -File scripts/deploy_vercel.ps1 -StageOnly

param(
    [string]$Stage = (Join-Path $env:TEMP "astra-vercel-stage"),
    [string]$Python = ".venv\Scripts\python.exe",
    [string]$Project = "sl-astracore",
    [switch]$StageOnly
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    & $Python scripts/prepare_vercel.py --out $Stage
    if ($LASTEXITCODE -ne 0) { throw "prepare_vercel failed" }

    & $Python -m astra.runtime.snapshot build --root $Stage --out (Join-Path $Stage "deploy")
    if ($LASTEXITCODE -ne 0) { throw "snapshot build failed" }

    if ($StageOnly) {
        Write-Output "stage ready: $Stage"
        return
    }

    # Pin the deployment to the real project. Passing a directory makes the CLI
    # look for .vercel inside the stage; with none there it used to derive a new
    # project from the folder name (astra-vercel-stage) and leave the production
    # alias untouched. The explicit -p flag targets the project the smoke probe
    # checks, and the stale link is removed so a bare `vercel` in the stage
    # cannot recreate the same mistake.
    $stageLink = Join-Path $Stage ".vercel"
    if (Test-Path $stageLink) { Remove-Item -Recurse -Force $stageLink }
    vercel deploy --prod -p $Project $Stage
    if ($LASTEXITCODE -ne 0) { throw "vercel deploy failed" }

    # A READY build is not a working release: verify the alias the user opens.
    & $Python scripts/smoke_production.py
    if ($LASTEXITCODE -ne 0) { throw "production probe failed" }
}
finally {
    Pop-Location
}
