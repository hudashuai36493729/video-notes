@echo off
chcp 65001 >nul
setlocal
title 停止视频学习笔记网页

echo 正在查找本工具的网页服务……
powershell -NoProfile -Command "$procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'video_notes\s+serve' }); if ($procs.Count -eq 0) { Write-Host '服务没有在运行。'; exit 1 }; $killed = 0; foreach ($p in $procs) { if (Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue; $killed++ } }; Start-Sleep -Milliseconds 800; if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) { Write-Host ('已尝试停止 ' + $killed + ' 个进程，但 8765 仍在监听。'); exit 1 } else { Write-Host ('网页服务已停止（结束 ' + $killed + ' 个进程）。') }"
if errorlevel 1 pause
