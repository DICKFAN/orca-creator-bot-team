<#
.SYNOPSIS
Orca Bots Token 消耗统计脚本 PowerShell 启动器（兼容 PowerShell 5.1 / 7+）。

.EXAMPLE
.\run_stats.ps1
.\run_stats.ps1 -Days 1
.\run_stats.ps1 -Days 7 -ByModel -ExportMd -ExportCsv
.\run_stats.ps1 -Bot 总编,选题研究员 -All
#>
[CmdletBinding()]
param(
    [string[]]$Bot,
    [int]$Days = 0,
    [string]$Since,
    [string]$Until,
    [switch]$All,
    [switch]$ByModel,
    [switch]$NoSessions,
    [switch]$ExportMd,
    [string]$ExportMdPath,
    [switch]$ExportCsv,
    [string]$ExportCsvPath,
    [switch]$Json,
    [switch]$ExcludeWorkers,
    [switch]$NoOrcaCli,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$RemainingArgs
)

$ErrorActionPreference = "Stop"

try {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = $utf8NoBom
    [Console]::InputEncoding = $utf8NoBom
    $OutputEncoding = $utf8NoBom
} catch {
}
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$scriptPath = Join-Path $PSScriptRoot "bot_token_stats.py"
if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "未找到统计脚本: $scriptPath"
}

function Resolve-PythonRunner {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd -and $pyCmd.Source -notlike "*\WindowsApps\python.exe") {
        return @{ Exe = $pyCmd.Source; Prefix = @() }
    }
    $py3Cmd = Get-Command python3 -ErrorAction SilentlyContinue
    if ($py3Cmd -and $py3Cmd.Source -notlike "*\WindowsApps\python3.exe") {
        return @{ Exe = $py3Cmd.Source; Prefix = @() }
    }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        return @{ Exe = $pyLauncher.Source; Prefix = @("-3") }
    }
    if ($pyCmd) {
        return @{ Exe = $pyCmd.Source; Prefix = @() }
    }
    throw "未找到可用的 Python 3（python / python3 / py）。请先安装 Python 3。"
}

$runner = Resolve-PythonRunner
$pyArgs = @()
$pyArgs += $runner.Prefix
$pyArgs += $scriptPath

if ($Bot) {
    foreach ($b in $Bot) {
        if (-not [string]::IsNullOrWhiteSpace($b)) {
            $pyArgs += @("--bot", $b)
        }
    }
}
if ($Days -gt 0) {
    $pyArgs += @("--days", $Days.ToString())
}
if (-not [string]::IsNullOrWhiteSpace($Since)) {
    $pyArgs += @("--since", $Since)
}
if (-not [string]::IsNullOrWhiteSpace($Until)) {
    $pyArgs += @("--until", $Until)
}
if ($All) {
    $pyArgs += "--all"
}
if ($ByModel) {
    $pyArgs += "--by-model"
}
if ($NoSessions) {
    $pyArgs += "--no-sessions"
}
if (-not [string]::IsNullOrWhiteSpace($ExportMdPath)) {
    $pyArgs += @("--export-md", $ExportMdPath)
} elseif ($ExportMd) {
    $pyArgs += "--export-md"
}
if (-not [string]::IsNullOrWhiteSpace($ExportCsvPath)) {
    $pyArgs += @("--export-csv", $ExportCsvPath)
} elseif ($ExportCsv) {
    $pyArgs += "--export-csv"
}
if ($Json) {
    $pyArgs += "--json"
}
if ($ExcludeWorkers) {
    $pyArgs += "--exclude-workers"
}
if ($NoOrcaCli) {
    $pyArgs += "--no-orca-cli"
}
if ($RemainingArgs) {
    $pyArgs += $RemainingArgs
}

& $runner.Exe @pyArgs
exit $LASTEXITCODE
