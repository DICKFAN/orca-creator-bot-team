<#
.SYNOPSIS
微信公众号图文一键存入草稿箱 PowerShell 启动器（仅点「保存为草稿」，绝不群发）。

.EXAMPLE
.\upload_wechat_draft.ps1 -HtmlFile "..\..\workspace\lead\example-wechat-pack\article.html" -Cover "..\..\workspace\lead\example-wechat-pack\cover.png" -Proof
.\upload_wechat_draft.ps1 -FromMd "..\..\workspace\script\2026-01-01-example-wechat.md" -TitleIndex 2 -ImagesDir "..\..\workspace\lead\example-wechat-pack" -Proof
#>
[CmdletBinding()]
param(
    [string]$HtmlFile,
    [string]$FromMd,
    [int]$TitleIndex = 1,
    [string]$Title,
    [string]$Summary,
    [string]$Author,
    [string]$Cover,
    [string]$ImagesDir,
    [string[]]$InlineImages,
    [switch]$StripVerifyTags,
    [string]$ExportHtml,
    [switch]$RenderOnly,
    [string]$CdpUrl = "http://127.0.0.1:9333",
    [switch]$AutoLaunch,
    [switch]$NoWaitLogin,
    [switch]$DryRun,
    [switch]$Proof,
    [string]$ProofPath,
    [switch]$KeepTab,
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

$scriptPath = Join-Path $PSScriptRoot "wechat_draft_uploader.py"
if (-not (Test-Path -LiteralPath $scriptPath)) {
    throw "未找到上传脚本: $scriptPath"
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
$pyArgs += @($scriptPath, "--cdp-url", $CdpUrl, "--title-index", $TitleIndex.ToString())

if (-not [string]::IsNullOrWhiteSpace($HtmlFile)) { $pyArgs += @("--html-file", $HtmlFile) }
if (-not [string]::IsNullOrWhiteSpace($FromMd)) { $pyArgs += @("--from-md", $FromMd) }
if (-not [string]::IsNullOrWhiteSpace($Title)) { $pyArgs += @("--title", $Title) }
if ($PSBoundParameters.ContainsKey("Summary")) { $pyArgs += @("--summary", $Summary) }
if (-not [string]::IsNullOrWhiteSpace($Author)) { $pyArgs += @("--author", $Author) }
if (-not [string]::IsNullOrWhiteSpace($Cover)) { $pyArgs += @("--cover", $Cover) }
if (-not [string]::IsNullOrWhiteSpace($ImagesDir)) { $pyArgs += @("--images-dir", $ImagesDir) }
if ($InlineImages) {
    $pyArgs += "--inline-images"
    foreach ($im in $InlineImages) {
        if (-not [string]::IsNullOrWhiteSpace($im)) { $pyArgs += $im }
    }
}
if ($StripVerifyTags) { $pyArgs += "--strip-verify-tags" }
if (-not [string]::IsNullOrWhiteSpace($ExportHtml)) { $pyArgs += @("--export-html", $ExportHtml) }
if ($RenderOnly) { $pyArgs += "--render-only" }
if ($AutoLaunch) { $pyArgs += "--auto-launch" }
if ($NoWaitLogin) { $pyArgs += "--no-wait-login" }
if ($DryRun) { $pyArgs += "--dry-run" }
if (-not [string]::IsNullOrWhiteSpace($ProofPath)) {
    $pyArgs += @("--proof", $ProofPath)
} elseif ($Proof) {
    $pyArgs += "--proof"
}
if ($KeepTab) { $pyArgs += "--keep-tab" }
if ($Json) { $pyArgs += "--json" }
if ($RemainingArgs) { $pyArgs += $RemainingArgs }

& $runner.Exe @pyArgs
exit $LASTEXITCODE
