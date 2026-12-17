<#
.SYNOPSIS
JSON 驱动「清透浅蓝白」批量卡片 PNG 渲染器 PowerShell 启动器。

.EXAMPLE
.\render_cards.ps1 -Spec "cards.json" -OutDir "..\..\workspace\lead\example-cards" -Json
#>
[CmdletBinding()]
param(
    [string]$Spec,
    [string]$OutDir,
    [switch]$ExampleSpec,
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

$scriptPath = Join-Path $PSScriptRoot "render_cards.py"
if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "未找到渲染脚本: $scriptPath"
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
$pyArgs += @($scriptPath)

if (-not [string]::IsNullOrWhiteSpace($Spec)) { $pyArgs += @("--spec", $Spec) }
if (-not [string]::IsNullOrWhiteSpace($OutDir)) { $pyArgs += @("--out-dir", $OutDir) }
if ($ExampleSpec) { $pyArgs += "--example-spec" }
if ($Json) { $pyArgs += "--json" }
if ($RemainingArgs) { $pyArgs += $RemainingArgs }

& $runner.Exe @pyArgs
exit $LASTEXITCODE
