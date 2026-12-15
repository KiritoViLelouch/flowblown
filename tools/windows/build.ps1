#requires -Version 7.4
[CmdletBinding()]
param(
    [string]$Python = 'python.exe',
    [string]$Out = (Join-Path $PSScriptRoot '../../out'),
    [string]$Cache = (Join-Path $PSScriptRoot '../../.cache'),
    [string]$Model
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (-not $IsWindows -or -not [Environment]::Is64BitProcess) { throw 'Run in PowerShell 7 x64 on Windows' }
$Root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$Python = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$Out = [IO.Path]::GetFullPath($Out, $PWD.Path)
$Cache = [IO.Path]::GetFullPath($Cache, $PWD.Path)
if ($Model) { $Model = (Resolve-Path -LiteralPath $Model).Path }
$git = (Get-Command git.exe).Source
$old = @{}
foreach ($key in @('DOTNET_CLI_TELEMETRY_OPTOUT','DOTNET_NOLOGO','NUGET_PACKAGES')) {
    $old[$key] = [Environment]::GetEnvironmentVariable($key)
}
Push-Location $Root
try {
    if (& $git status --porcelain --untracked-files=all) { throw 'Build from a clean checkout' }
    $sha = (& $git rev-parse HEAD).Trim()
    $target = Join-Path $Out ('FlowBlown-1.0-windows-x64-' + $sha.Substring(0,10) + '.zip')
    if (Test-Path -LiteralPath $target) { throw "Choose a fresh output directory. $target already exists." }
    & $Python -I -B -c "import sys,platform,struct; assert platform.machine().upper()=='AMD64' and sys.version_info[:3]==(3,12,10) and struct.calcsize('P')==8, 'CPython 3.12.10 x64 required'"
    & $Python -I -B -X utf8 ui/contract/generate.py --check
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
    $env:DOTNET_NOLOGO = '1'
    if (-not $env:NUGET_PACKAGES) { $env:NUGET_PACKAGES = Join-Path $Cache 'nuget' }
    $stage = Join-Path $Cache ('stage-' + [guid]::NewGuid().ToString('N'))
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    Write-Host "Building $sha in $stage"
    Push-Location 'ui/web'
    try {
        & npm.cmd ci --ignore-scripts --no-audit --no-fund
        & npm.cmd run build
    } finally { Pop-Location }
    & (Join-Path $PSScriptRoot 'icon.ps1') -Output (Join-Path $Root 'shell/FlowBlown.Launcher/FlowBlown.ico')
    Push-Location 'shell'
    try {
        foreach ($project in @('FlowBlown.Launcher', 'PromptOptimizer.Shell')) {
            & dotnet.exe restore $project --locked-mode --configfile NuGet.config
            & dotnet.exe publish $project -c Release --no-restore --no-self-contained -o (Join-Path $stage $project) '-p:DebugType=none' '-p:DebugSymbols=false' "-p:PathMap=$Root=."
        }
    } finally { Pop-Location }
    if ((& $git status --porcelain) -or ((& $git rev-parse HEAD).Trim() -ne $sha)) {
        throw 'The source changed during build'
    }
    & $Python -I -B -X utf8 tools/windows/pack.py --cache $Cache --out $Out --stage $stage --commit $sha
    if ($Model) {
        & $Python -I -B -X utf8 tools/windows/pack_voice.py --model $Model --cache $Cache --out $Out
    }
    & $Python -I -B -X utf8 tools/windows/checksums.py --main $target
} finally {
    Pop-Location
    foreach ($key in $old.Keys) { [Environment]::SetEnvironmentVariable($key, $old[$key]) }
}
