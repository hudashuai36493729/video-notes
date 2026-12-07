@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 视频学习笔记 - 本地网页

set "URL=http://127.0.0.1:8765"
set "PY=%~dp0.venv\Scripts\python.exe"

if not exist "%PY%" (
    echo [错误] 找不到虚拟环境：%PY%
    echo         请先按 README 第 2 节安装依赖。
    pause
    exit /b 1
)

rem 已经有一个服务在跑：直接打开页面，避免重复启动报端口占用
call :check_health
if not errorlevel 1 (
    echo 检测到服务已在运行，直接打开页面……
    start "" "%URL%"
    exit /b 0
)

rem 端口被别的程序占着（不是本工具）
netstat -ano | findstr ":8765" | findstr "LISTENING" >nul
if not errorlevel 1 (
    echo [错误] 端口 8765 已被其他程序占用，无法启动。
    echo         请关闭占用该端口的程序，或修改本脚本与 config 里的端口。
    pause
    exit /b 1
)

echo ============================================
echo   视频学习笔记 - 本地网页
echo   浏览器会自动打开：%URL%
echo   关闭本窗口即停止服务
echo ============================================
echo.

"%PY%" -m video_notes serve --port 8765 --open
echo.
echo 服务已停止。按任意键关闭窗口。
pause >nul
exit /b 0

:check_health
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri '%URL%/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }"
exit /b %errorlevel%
