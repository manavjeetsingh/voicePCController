<#
.SYNOPSIS
    Installs prerequisites, dependencies, and configures the Local LLM PC Controller app on Windows.

.DESCRIPTION
    1. Initializes the windows-mcp Git submodule if needed.
    2. Installs uv (Astral Python package manager) if not already installed.
    3. Installs Python 3.14 via uv and syncs dependencies for both voicePCController and windows-mcp.
    4. Checks available local Ollama models and asks you to select one (or asks you to download
       a model and re-run if none are installed).
    5. Optionally creates a Desktop shortcut to launch the app.

.EXAMPLE
    .\install_windows.ps1
    .\install_windows.ps1 -CreateDesktopShortcut
#>
param(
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
}

function Get-OllamaModels {
    $prevErrorAction = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $rawOutput = & ollama list 2>&1
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prevErrorAction
    }

    if ($exitCode -ne 0) {
        $errText = ($rawOutput | Out-String).Trim()
        throw "Could not query Ollama models (make sure Ollama is running). Details: $errText"
    }

    $models = @()
    foreach ($line in $rawOutput) {
        $text = "$line".Trim()
        if (-not $text -or $text -match '^NAME\s+') {
            continue
        }
        $parts = $text -split '\s+'
        if ($parts.Count -gt 0 -and $parts[0]) {
            $models += $parts[0]
        }
    }
    return $models
}

function Save-SelectedModel {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ModelName
    )

    $ConfigDir = Join-Path -Path $env:USERPROFILE -ChildPath '.voice_pc_controller'
    $ConfigPath = Join-Path -Path $ConfigDir -ChildPath 'config.json'
    New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null

    $cfg = @{}
    if (Test-Path -Path $ConfigPath) {
        try {
            $existing = Get-Content -Path $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($existing) {
                foreach ($prop in $existing.PSObject.Properties) {
                    $cfg[$prop.Name] = $prop.Value
                }
            }
        }
        catch {
            $cfg = @{}
        }
    }

    $cfg['model'] = $ModelName
    $json = $cfg | ConvertTo-Json -Depth 10
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($ConfigPath, $json, $utf8NoBom)
    return $ConfigPath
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

Write-Host 'Pre-downloading local multi-accent voice input model (nemo-parakeet-tdt-0.6b-v3 int8)...'
$asrCode = Invoke-Native -FilePath 'uv' -Arguments @(
    '--directory', $ScriptDir, 'run', 'python', '-c',
    'import onnx_asr; onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", quantization="int8")'
) -AllowFailure
if ($asrCode -ne 0) {
    Write-Warning 'Could not pre-download the voice model right now; it will download automatically when you open the app.'
}

Write-Host 'Installing windows-mcp dependencies (this may take a minute on first run)...'
Invoke-Native -FilePath 'uv' -Arguments @('--directory', $WindowsMcpDir, 'sync', '--python', '3.14') | Out-Null

# Step 3b: Ensure Node.js (npx) is installed and pre-cache @playwright/mcp for Edge browser clicking
Write-Host "`n[3b/5] Checking Node.js and Playwright MCP (@playwright/mcp)..." -ForegroundColor Yellow
Refresh-UserPath
if (-not (Get-Command npx -ErrorAction SilentlyContinue)) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Host 'Node.js not found. Attempting installation via winget...'
        $nodeCode = Invoke-Native -FilePath 'winget' -Arguments @(
            'install', '--id', 'OpenJS.NodeJS.LTS', '-e',
            '--accept-package-agreements', '--accept-source-agreements'
        ) -AllowFailure
        Refresh-UserPath
        if ($nodeCode -ne 0 -or -not (Get-Command npx -ErrorAction SilentlyContinue)) {
            Write-Warning 'Could not automatically install Node.js. Install Node.js LTS from https://nodejs.org to enable Playwright MCP.'
        }
    }
    else {
        Write-Warning 'Node.js (npx) is not installed. Install Node.js LTS from https://nodejs.org to enable Playwright MCP.'
    }
}

if (Get-Command npx -ErrorAction SilentlyContinue) {
    Write-Host 'Pre-caching @playwright/mcp@latest...'
    $pwCode = Invoke-Native -FilePath 'npx' -Arguments @('-y', '@playwright/mcp@latest', '--version') -AllowFailure
    if ($pwCode -ne 0) {
        Write-Warning 'Could not pre-cache @playwright/mcp right now; it will download on first launch.'
    }
}

# Step 4: Check Ollama & let the user pick from installed local models
Write-Host "`n[4/5] Checking available Ollama models..." -ForegroundColor Yellow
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
            Write-Host ''
            Write-Warning 'Ollama could not be installed automatically.'
            Write-Host 'Please install Ollama from https://ollama.com/download, download a tool-calling model (e.g., ollama pull llama3.1:8b), and then re-run .\install_windows.ps1.' -ForegroundColor Yellow
            exit 1
        }
    }
    else {
        Write-Host ''
        Write-Warning 'Ollama is not installed.'
        Write-Host 'Please install Ollama from https://ollama.com/download, download a tool-calling model (e.g., ollama pull llama3.1:8b), and then re-run .\install_windows.ps1.' -ForegroundColor Yellow
        exit 1
    }
}

try {
    [string[]]$AvailableModels = @(Get-OllamaModels)
}
catch {
    Write-Host ''
    Write-Warning $_.Exception.Message
    Write-Host 'Please start the Ollama app, make sure at least one model is downloaded, and re-run .\install_windows.ps1.' -ForegroundColor Yellow
    exit 1
}

if ($AvailableModels.Count -eq 0) {
    Write-Host ''
    Write-Warning 'No local Ollama models are currently installed.'
    Write-Host 'Please download a tool-calling model first, for example:' -ForegroundColor Yellow
    Write-Host '  ollama pull qwen3:8b'
    Write-Host '  ollama pull llama3.1:8b'
    Write-Host '  ollama pull qwen2.5:7b'
    Write-Host "`nAfter downloading a model, re-run .\install_windows.ps1 to finish setup." -ForegroundColor Cyan
    exit 1
}

Write-Host "`nAvailable local Ollama models:" -ForegroundColor Cyan
for ($i = 0; $i -lt $AvailableModels.Count; $i++) {
    Write-Host ("  [{0}] {1}" -f ($i + 1), $AvailableModels[$i])
}

$SelectedModel = $null
while (-not $SelectedModel) {
    $choice = (Read-Host "`nEnter the number of the model to use [1-$($AvailableModels.Count)]").Trim()
    $parsed = 0
    if ([int]::TryParse($choice, [ref]$parsed) -and $parsed -ge 1 -and $parsed -le $AvailableModels.Count) {
        $SelectedModel = $AvailableModels[$parsed - 1]
    }
    else {
        Write-Host "Invalid selection. Please enter a number between 1 and $($AvailableModels.Count)." -ForegroundColor Red
    }
}

$SavedConfigPath = Save-SelectedModel -ModelName $SelectedModel
Write-Host "Selected model '$SelectedModel' saved to $SavedConfigPath." -ForegroundColor Green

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
Write-Host "Configured model: $SelectedModel" -ForegroundColor Cyan
Write-Host 'To start the app, run:' -ForegroundColor Cyan
Write-Host '  .\run_app.ps1'
Write-Host "`nTip: Re-run with -CreateDesktopShortcut to add a clickable Desktop icon."
