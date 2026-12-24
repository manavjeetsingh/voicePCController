Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ScriptDir = $PSScriptRoot
$SubmodulePath = 'windows-mcp'
$TargetDir = Join-Path -Path $ScriptDir -ChildPath $SubmodulePath

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Error 'git is not installed or not in PATH.'
    exit 1
}

function Invoke-Git {
    param(
        [Parameter(Mandatory = $true)]
        [string[]]$Arguments
    )

    $prevErrorAction = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & git @Arguments
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevErrorAction
    }

    if ($exitCode -ne 0) {
        throw "git $($Arguments -join ' ') failed with exit code $exitCode."
    }
}

Invoke-Git -Arguments @('-C', $ScriptDir, 'submodule', 'sync', '--', $SubmodulePath)

$GitPath = Join-Path -Path $TargetDir -ChildPath '.git'

if (-not (Test-Path -Path $GitPath)) {
    Write-Host "Initializing and fetching latest updates for submodule '$SubmodulePath'..."
    Invoke-Git -Arguments @('-C', $ScriptDir, 'submodule', 'update', '--init', '--remote', '--', $SubmodulePath)
    $HeadShort = (Invoke-Git -Arguments @('-C', $TargetDir, 'rev-parse', '--short', 'HEAD') | Out-String).Trim()
    Write-Host "Done. $SubmodulePath is at $HeadShort."
    exit 0
}

$StatusOutput = Invoke-Git -Arguments @('-C', $TargetDir, 'status', '--porcelain') | Out-String
if (-not [string]::IsNullOrWhiteSpace($StatusOutput)) {
    Write-Error "'$TargetDir' has uncommitted local changes. Commit, stash, or discard them before pulling updates."
    exit 1
}

$OldRev = (Invoke-Git -Arguments @('-C', $TargetDir, 'rev-parse', 'HEAD') | Out-String).Trim()

Write-Host "Fetching latest updates for submodule '$SubmodulePath'..."
Invoke-Git -Arguments @('-C', $ScriptDir, 'submodule', 'update', '--init', '--remote', '--', $SubmodulePath)

$NewRev = (Invoke-Git -Arguments @('-C', $TargetDir, 'rev-parse', 'HEAD') | Out-String).Trim()

if ($OldRev -eq $NewRev) {
    $NewShort = (Invoke-Git -Arguments @('-C', $TargetDir, 'rev-parse', '--short', 'HEAD') | Out-String).Trim()
    Write-Host "$SubmodulePath is already up to date at $NewShort."
}
else {
    $OldShort = (Invoke-Git -Arguments @('-C', $TargetDir, 'rev-parse', '--short', $OldRev) | Out-String).Trim()
    $NewShort = (Invoke-Git -Arguments @('-C', $TargetDir, 'rev-parse', '--short', $NewRev) | Out-String).Trim()
    Write-Host "Updated $SubmodulePath`: $OldShort -> $NewShort"
    Invoke-Git -Arguments @('-C', $TargetDir, 'log', '--oneline', "$OldRev..$NewRev")
    Write-Host "Tip: Commit the updated submodule pointer in the parent repo with: git add $SubmodulePath; git commit -m `"Update $SubmodulePath submodule`""
}
