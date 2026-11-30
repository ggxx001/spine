@echo off
chcp 65001 >nul
rem 脊髓面板 · 一键启动（2026-11-22）
set PANEL=D:\嘎嘎大鱼\工具\界面反射\面板
set PY=python
powershell -NoProfile -Command "try{(Invoke-WebRequest -Uri 'http://127.0.0.1:8813/api/health' -TimeoutSec 2 -UseBasicParsing)|Out-Null; exit 0}catch{exit 1}"
if %errorlevel%==0 goto open
echo 启动面板服务（8813）...
start "" /min cmd /c "cd /d D:\嘎嘎大鱼 && %PY% 工具\后台跑.py %PANEL%\服务.py"
ping -n 3 127.0.0.1 >nul
:open
start "" "http://127.0.0.1:8813/"
