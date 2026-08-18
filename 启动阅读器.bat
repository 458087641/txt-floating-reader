@echo off
rem 悬浮 TXT 阅读器启动脚本
cd /d "%~dp0"
python main.py %*
pause
