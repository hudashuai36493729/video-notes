# 一键端到端检查：环境体检 → 三平台下载探针 →（可选）生成真实笔记
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\e2e_check.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\e2e_check.ps1 -WithNotes
param(
    [switch]$WithNotes,
    [string]$BilibiliUrl = "https://www.bilibili.com/video/BV1GJ411x7h7",
    [string]$DouyinUrl = "https://www.douyin.com/video/6961737553342991651",
    [string]$XhsUrl = ""
)

$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $PSScriptRoot)
$env:PYTHONIOENCODING = "utf-8"
$python = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "找不到 .venv，请先按 README 安装依赖" -ForegroundColor Red
    exit 1
}

Write-Host "`n=== 1/4 环境体检 ===" -ForegroundColor Cyan
& $python -m video_notes doctor

Write-Host "`n=== 2/4 下载探针 ===" -ForegroundColor Cyan
$urls = @($BilibiliUrl, $DouyinUrl)
if ($XhsUrl) { $urls += $XhsUrl }
& $python -m video_notes probe @urls

if ($WithNotes) {
    Write-Host "`n=== 3/4 生成 B站笔记 ===" -ForegroundColor Cyan
    & $python -m video_notes note $BilibiliUrl
    Write-Host "`n=== 4/4 生成抖音笔记 ===" -ForegroundColor Cyan
    & $python -m video_notes note $DouyinUrl
    Write-Host "`n生成结果：" -ForegroundColor Cyan
    & $python -m video_notes list --limit 5
} else {
    Write-Host "`n（加 -WithNotes 可额外生成两条真实笔记）" -ForegroundColor DarkGray
}
