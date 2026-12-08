<#
.SYNOPSIS
内容创作者团队交付物一键机械验收 PowerShell 启动器（兼容 PowerShell 5.1 / 7+）。

.EXAMPLE
.\run_check.ps1 -Path "..\..\workspace\script\2026-01-01-example-xhs.md"
.\run_check.ps1 -Path "..\..\workspace\research\2026-01-01-example-topics.md" -Json
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Path,
    [ValidateSet("auto", "research", "script", "distribution", "lead")]
    [string]$Type = "auto",
    [ValidateSet("auto", "wechat", "xhs", "bilibili", "x")]
    [string]$Platform = "auto",
    [switch]$Strict,
    [switch]$Json,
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

$scriptPath = Join-Path $PSScriptRoot "check_deliverable.py"
if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "未找到验收脚本: $scriptPath"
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
    throw "未找到可用的 Python 3（python / python3 / py）。"
}

$runner = Resolve-PythonRunner
$pyArgs = @()
$pyArgs += $runner.Prefix
$pyArgs += @($scriptPath, $Path, "--type", $Type, "--platform", $Platform)
if ($Strict) {
    $pyArgs += "--strict"
}
if ($Json) {
    $pyArgs += "--json"
}
if ($RemainingArgs) {
    $pyArgs += $RemainingArgs
}

& $runner.Exe @pyArgs
exit $LASTEXITCODE
