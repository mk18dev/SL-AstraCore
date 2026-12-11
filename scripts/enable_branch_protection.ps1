# Applies (or re-applies) the branch protection this repository expects on main.
#
# The vault token used by the agent has push access but not administration on
# mk18dev/SL-AstraCore, so this is a one-command job for the account that owns
# the repository:
#
#   $env:GITHUB_ADMIN_TOKEN = "<token with repo admin>"
#   pwsh -File scripts/enable_branch_protection.ps1
#
# Read it back afterwards with -VerifyOnly; the script prints what GitHub
# actually stored, it does not assume the write worked.

param(
    [string]$Owner = "mk18dev",
    [string]$Repo = "SL-AstraCore",
    [string]$Branch = "main",
    [string]$RequiredCheck = "CI required gate",
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"
$token = $env:GITHUB_ADMIN_TOKEN
if (-not $token) { throw "set GITHUB_ADMIN_TOKEN to a token with repo administration" }

$headers = @{
    Authorization = "Bearer $token"
    Accept        = "application/vnd.github+json"
}
$base = "https://api.github.com/repos/$Owner/$Repo/branches/$Branch/protection"

if (-not $VerifyOnly) {
    $body = @{
        required_status_checks          = @{ strict = $true; contexts = @($RequiredCheck) }
        enforce_admins                  = $true
        required_pull_request_reviews   = $null
        restrictions                    = $null
        allow_force_pushes              = $false
        allow_deletions                 = $false
        required_conversation_resolution = $true
    } | ConvertTo-Json -Depth 6

    Invoke-RestMethod -Method Put -Uri $base -Headers $headers -Body $body -ContentType "application/json" | Out-Null
}

$p = Invoke-RestMethod -Uri $base -Headers $headers
Write-Output ("enforce_admins            = {0}" -f $p.enforce_admins.enabled)
Write-Output ("strict (up to date)       = {0}" -f $p.required_status_checks.strict)
Write-Output ("required checks           = {0}" -f ($p.required_status_checks.contexts -join ", "))
Write-Output ("required reviews          = {0}" -f $p.required_pull_request_reviews.required_approving_review_count)
Write-Output ("conversation resolution   = {0}" -f $p.required_conversation_resolution.enabled)
Write-Output ("force pushes allowed      = {0}" -f $p.allow_force_pushes.enabled)
Write-Output ("deletions allowed         = {0}" -f $p.allow_deletions.enabled)
