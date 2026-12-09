@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [知域 ZhiYu] 正在启动统一 MAR 后端与双端真机交互展示台...
python start_zhiyu.py %*
pause
