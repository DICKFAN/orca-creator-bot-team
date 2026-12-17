<#
.SYNOPSIS
低上下文消耗的批量选题抓取工具 PowerShell 启动器（兼容 PowerShell 5.1 / 7+）。

.EXAMPLE
.\run_fetch.ps1 -Url "https://aihot.news/hot"
.\run_fetch.ps1 -Url "https://aihot.news/hot","https://news.ycombinator.com" -Hn 10
.\run_fetch.ps1 -UrlsFile ".\sources.txt" -MaxItems 10 -Json
#>
[CmdletBinding()]
param(
    [string[]]$Url,
    [string]$UrlsFile,
    [int]$Hn = 0,
    [int]$MaxItems = 15,
    [int]$MaxSnippet = 140,
    [int]$MaxStdoutChars = 3800,
    [double]$Timeout = 12.0,
    [string]$Out,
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

$scriptPath = Join-Path $PSScriptRoot "fetch_topics.py"
if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "未找到抓取脚本: $scriptPath"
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

if ($Url) {
    foreach ($u in $Url) {
        if (-not [string]::IsNullOrWhiteSpace($u)) {
            $pyArgs += @("--url", $u)
        }
    }
}
if (-not [string]::IsNullOrWhiteSpace($UrlsFile)) {
    $pyArgs += @("--urls-file", $UrlsFile)
}
if ($Hn -gt 0) {
    $pyArgs += @("--hn", $Hn.ToString())
}
$pyArgs += @("--max-items", $MaxItems.ToString())
$pyArgs += @("--max-snippet", $MaxSnippet.ToString())
$pyArgs += @("--max-stdout-chars", $MaxStdoutChars.ToString())
$pyArgs += @("--timeout", $Timeout.ToString([System.Globalization.CultureInfo]::InvariantCulture))

if (-not [string]::IsNullOrWhiteSpace($Out)) {
    $pyArgs += @("--out", $Out)
}
if ($Json) {
    $pyArgs += "--json"
}
if ($RemainingArgs) {
    $pyArgs += $RemainingArgs
}

& $runner.Exe @pyArgs
exit $LASTEXITCODE
