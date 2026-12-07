@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   视频学习笔记 - 生成一条笔记
echo   支持：抖音 / 小红书 / B站
echo   小红书请用 App 分享的完整链接（含 xsec_token）
echo ============================================
echo.
set /p URL=粘贴视频链接或整段分享文案，然后回车：
if "%URL%"=="" goto end
echo.
".venv\Scripts\python.exe" -m video_notes note "%URL%"
echo.
echo 笔记已写入 output 目录，也可以在网页里查看：
echo   http://127.0.0.1:8765
echo.
pause
:end
