@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Wait for the current request to finish, then restart only this writing service.
ping -n 3 127.0.0.1 >nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and ($_.CommandLine -match 'uvicorn app.main:app') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
ping -n 2 127.0.0.1 >nul
set "NOVEL_WRITER_ARTICLE_ROOT=D:\Article"
start "Novel Writer" cmd /k python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
