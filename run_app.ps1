Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ScriptDir = $PSScriptRoot

# Refresh PATH from registry + standard uv install locations so newly installed uv works
# without requiring the user to close and reopen PowerShell.
$machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
$candidates = @(
    (Join-Path $env:USERPROFILE '.local\bin'),
    (Join-Path $env:USERPROFILE '.cargo\bin'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Ollama'),
    (Join-Path $env:ProgramFiles 'nodejs')
)
if ($machinePath) { $candidates += ($machinePath -split ';') }
if ($userPath) { $candidates += ($userPath -split ';') }

$currentParts = $env:PATH -split ';'
foreach ($dir in $candidates) {
    if ($dir -and (Test-Path -Path $dir) -and ($currentParts -notcontains $dir)) {
        $env:PATH = "$dir;$env:PATH"
        $currentParts = $env:PATH -split ';'
    }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "uv is not installed or not in PATH. Run .\install_windows.ps1 first, or install uv with: powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`""
    exit 1
}

Push-Location $ScriptDir
try {
    & uv run voice-pc-controller
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
