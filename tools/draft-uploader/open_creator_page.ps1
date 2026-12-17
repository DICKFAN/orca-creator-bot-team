<#
.SYNOPSIS
0-Token 一键打开/置顶小红书或微信公众号创作者后台页面（直连常驻 Chrome 9333 端口）。

.EXAMPLE
.\open_creator_page.ps1 -Platform xhs
#>
[CmdletBinding()]
param(
    [ValidateSet("xhs", "wechat", "both")]
    [string]$Platform = "xhs",
    [string]$CdpUrl = "http://127.0.0.1:9333",
    [switch]$NewTab,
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

$scriptPath = Join-Path $PSScriptRoot "open_creator_page.py"
if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "未找到脚本: $scriptPath"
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
    throw "未找到可用的 Python 3。"
}

$runner = Resolve-PythonRunner
$pyArgs = @()
$pyArgs += $runner.Prefix
$pyArgs += @($scriptPath, "--platform", $Platform, "--cdp-url", $CdpUrl)

if ($NewTab) { $pyArgs += "--new-tab" }
if ($Json) { $pyArgs += "--json" }
if ($RemainingArgs) { $pyArgs += $RemainingArgs }

& $runner.Exe @pyArgs
exit $LASTEXITCODE
