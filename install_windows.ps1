<#
.SYNOPSIS
    Installs prerequisites, dependencies, and the Local LLM PC Controller app on Windows.

.DESCRIPTION
    1. Initializes the windows-mcp Git submodule if needed.
    2. Installs uv (Astral Python package manager) if not already installed.
    3. Installs Python 3.14 via uv and syncs dependencies for both voicePCController and windows-mcp.
    4. Checks for Ollama (attempts winget install if missing) and pulls a tool-calling model.
    5. Optionally creates a Desktop shortcut to launch the app.

.EXAMPLE
    .\install_windows.ps1
    .\install_windows.ps1 -Model llama3.1:8b -CreateDesktopShortcut
    .\install_windows.ps1 -SkipModelPull
#>
param(
    [string]$Model = 'qwen3:8b',
    [switch]$SkipModelPull,
    [switch]$CreateDesktopShortcut
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$ScriptDir = $PSScriptRoot
$WindowsMcpDir = Join-Path -Path $ScriptDir -ChildPath 'windows-mcp'

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)]
        [string]$FilePath,
        [string[]]$Arguments = @(),
        [switch]$AllowFailure
    )

    $prevErrorAction = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $FilePath @Arguments | Out-Host
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevErrorAction
    }

    if (-not $AllowFailure -and $exitCode -ne 0) {
        throw "$FilePath $($Arguments -join ' ') failed with exit code $exitCode."
    }
    return $exitCode
}

function Refresh-UserPath {
    $machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $candidates = @(
        (Join-Path $env:USERPROFILE '.local\bin'),
        (Join-Path $env:USERPROFILE '.cargo\bin'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Ollama')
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
}

Write-Host "`n=== Local LLM PC Controller - Windows Installer ===" -ForegroundColor Cyan

# Step 1: Ensure windows-mcp submodule is present
Write-Host "`n[1/5] Checking windows-mcp submodule..." -ForegroundColor Yellow
$McpGitPath = Join-Path -Path $WindowsMcpDir -ChildPath '.git'
if (-not (Test-Path -Path $McpGitPath)) {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-Error 'git is not installed or not in PATH. Install Git for Windows first: https://git-scm.com/download/win'
        exit 1
    }
    Write-Host 'Initializing windows-mcp submodule...'
    Invoke-Native -FilePath 'git' -Arguments @('-C', $ScriptDir, 'submodule', 'update', '--init', '--recursive') | Out-Null
}
else {
    Write-Host 'windows-mcp submodule is already initialized.'
}

# Step 2: Ensure uv is installed
Write-Host "`n[2/5] Checking uv..." -ForegroundColor Yellow
Refresh-UserPath
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'Installing uv...'
    $prevErrorAction = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        Invoke-RestMethod -Uri 'https://astral.sh/uv/install.ps1' | Invoke-Expression
    }
    finally {
        $ErrorActionPreference = $prevErrorAction
    }
    Refresh-UserPath
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Error 'uv was installed but is not yet visible in PATH. Please close and reopen PowerShell, then re-run .\install_windows.ps1.'
        exit 1
    }
}
Invoke-Native -FilePath 'uv' -Arguments @('--version') | Out-Null

# Step 3: Install Python 3.14 and sync dependencies for both app and windows-mcp
Write-Host "`n[3/5] Installing Python 3.14 and syncing dependencies..." -ForegroundColor Yellow
Invoke-Native -FilePath 'uv' -Arguments @('python', 'install', '3.14') | Out-Null

Write-Host 'Installing voicePCController dependencies...'
Invoke-Native -FilePath 'uv' -Arguments @('--directory', $ScriptDir, 'sync', '--python', '3.14') | Out-Null

Write-Host 'Installing windows-mcp dependencies (this may take a minute on first run)...'
Invoke-Native -FilePath 'uv' -Arguments @('--directory', $WindowsMcpDir, 'sync', '--python', '3.14') | Out-Null

# Step 4: Check Ollama & pull default tool-calling model
Write-Host "`n[4/5] Checking Ollama..." -ForegroundColor Yellow
Refresh-UserPath
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host 'Ollama not found. Attempting installation via winget...'
        $code = Invoke-Native -FilePath 'winget' -Arguments @(
            'install', '--id', 'Ollama.Ollama', '-e',
            '--accept-package-agreements', '--accept-source-agreements'
        ) -AllowFailure
        Refresh-UserPath
        if ($code -ne 0 -or -not (Get-Command ollama -ErrorAction SilentlyContinue)) {
            Write-Warning 'Could not automatically install Ollama. Please install it manually from https://ollama.com/download'
        }
    }
    else {
        Write-Warning 'Ollama is not installed. Download it from https://ollama.com/download'
    }
}

if (Get-Command ollama -ErrorAction SilentlyContinue) {
    if ($SkipModelPull) {
        Write-Host 'Skipping Ollama model pull (-SkipModelPull specified).'
    }
    else {
        Write-Host "Pulling Ollama model '$Model' (make sure the Ollama app/service is running)..."
        $pullCode = Invoke-Native -FilePath 'ollama' -Arguments @('pull', $Model) -AllowFailure
        if ($pullCode -ne 0) {
            Write-Warning "Could not pull '$Model' right now. Start Ollama and run: ollama pull $Model"
        }
    }
}

# Step 5: Optional Desktop shortcut
Write-Host "`n[5/5] Finalizing setup..." -ForegroundColor Yellow
if ($CreateDesktopShortcut) {
    $DesktopDir = [Environment]::GetFolderPath('Desktop')
    $ShortcutPath = Join-Path -Path $DesktopDir -ChildPath 'Local LLM PC Controller.lnk'
    $RunScript = Join-Path -Path $ScriptDir -ChildPath 'run_app.ps1'

    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = 'powershell.exe'
    $Shortcut.Arguments = "-ExecutionPolicy Bypass -WindowStyle Hidden -File `"$RunScript`""
    $Shortcut.WorkingDirectory = $ScriptDir
    $Shortcut.Description = 'Launch Local LLM PC Controller (Ollama + windows-mcp)'
    $Shortcut.Save()
    Write-Host "Created Desktop shortcut: $ShortcutPath"
}

Write-Host "`nInstallation complete!" -ForegroundColor Green
Write-Host 'To start the app, run:' -ForegroundColor Cyan
Write-Host '  .\run_app.ps1'
Write-Host "`nTip: Re-run with -CreateDesktopShortcut to add a clickable Desktop icon."
